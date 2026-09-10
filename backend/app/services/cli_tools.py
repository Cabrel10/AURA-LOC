"""
CLI tools service — wraps all OSINT tools via subprocess.
Each run_<tool> function returns a dict with the raw results.
"""
import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

PENTEST_DIR = Path(os.environ.get("PENTEST_DIR", "/home/ubuntu/pentest"))
PHONEINFOGA_CMD = os.environ.get("PHONEINFOGA_CMD", "phoneinfoga")
CONDA_PYTHON = "/home/ubuntu/webapp/MORNINGSTAR/miniconda3/envs/trading_env/bin/python"
CONDA_BIN = "/home/ubuntu/webapp/MORNINGSTAR/miniconda3/bin/conda"
CONDA_RUN = [CONDA_BIN, "run", "--no-capture-output", "-n", "trading_env"]

TIMEOUT_DEFAULT = 120
TIMEOUT_LONG = 240
# Maigret scans hundreds of sites and legitimately takes several minutes even
# when restricted to top sites — give it room so it actually finishes.
TIMEOUT_EXTRA = 600


def _conda(cmd: list, timeout: int = TIMEOUT_DEFAULT, cwd: Optional[str] = None) -> dict:
    """Run a command inside the trading_env conda environment."""
    full_cmd = CONDA_RUN + cmd
    full_cmd_str = ' '.join(full_cmd)
    logger.info(f"[_conda] Executing: {full_cmd_str}")
    try:
        proc = subprocess.run(
            full_cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
        )
        return {
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
            "returncode": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"error": f"timeout after {timeout}s", "returncode": -1}
    except FileNotFoundError as exc:
        return {"error": f"command not found: {exc}", "returncode": -1}


def _source_cli(
    source_dir: Path,
    module: str,
    args: list[str],
    timeout: int = TIMEOUT_DEFAULT,
) -> dict:
    """Run a local Python tool source tree without installing it globally."""
    if not source_dir.is_dir():
        return {
            "error": f"source directory not found: {source_dir}",
            "returncode": -1,
        }

    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(source_dir), env.get("PYTHONPATH", "")])
    )
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        proc = subprocess.run(
            [CONDA_PYTHON, "-c", f"from {module}.core import main; main()", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=source_dir,
            env=env,
        )
        return {
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
            "returncode": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"error": f"timeout after {timeout}s", "returncode": -1}
    except (FileNotFoundError, OSError) as exc:
        return {"error": str(exc), "returncode": -1}


def _positive_result_lines(output: str, legend: str) -> list[str]:
    """Return actual positive matches while excluding a CLI legend line."""
    return [
        line.strip()
        for line in output.splitlines()
        if line.strip().startswith("[+] ")
        and not line.strip().startswith(legend)
    ]


# Donation/promo banner lines printed by upstream OSINT tools (megadose
# holehe/ignorant, hackunderway SearchPhone, ...). They must never be stored in
# tool results nor shown in the dashboard.
_BANNER_MARKERS = (
    "For BTC Donations",
    "BTC Donations",
    "Donations:",
    "buymeacoffee.com",
    "Twitter : @palenath",
    "Github : https://github.com/megadose",
)


def _strip_banner(output: str) -> str:
    """Remove upstream donation/promo banner lines from captured stdout."""
    if not output:
        return output
    kept = [
        line for line in output.splitlines()
        if not any(marker in line for marker in _BANNER_MARKERS)
    ]
    return "\n".join(kept).strip()


def _extract_json_block(stdout: str) -> Optional[str]:
    """Extract a JSON document from noisy CLI stdout.

    Naively scanning for the first '{' or '[' character misfires on progress
    bars and banners (e.g. '[====>   ] 45%'). Instead, only consider *lines*
    that start with '{' or '[' and decode from there with ``raw_decode`` so
    trailing non-JSON text is tolerated.
    """
    if not stdout:
        return None
    decoder = json.JSONDecoder()
    offset = 0
    for line in stdout.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith("{") or stripped.startswith("["):
            start = offset + (len(line) - len(stripped))
            try:
                _, end = decoder.raw_decode(stdout, start)
                return stdout[start:end]
            except json.JSONDecodeError:
                pass
        offset += len(line)
    return None


# ─── Individual wrappers ──────────────────────────────────────────────────────

def _parse_phoneinfoga_output(output: str) -> dict:
    """Parse PhoneInfoga text output and extract key information."""
    parsed = {}
    
    # Extract country, local, E164, international format
    for line in output.split('\n'):
        line = line.strip()
        
        if line.startswith('Country:'):
            parsed['country'] = line.split(':', 1)[1].strip()
        elif line.startswith('E164:'):
            parsed['e164'] = line.split(':', 1)[1].strip()
        elif line.startswith('International:'):
            parsed['international'] = line.split(':', 1)[1].strip()
        elif line.startswith('Local:'):
            parsed['local'] = line.split(':', 1)[1].strip()
    
    return parsed


def run_phoneinfoga(target: str) -> dict:
    """Run PhoneInfoga CLI and parse text output."""
    # Normalize number format
    num = target if target.startswith('+') else f"+{target}"
    
    # DEBUG: Log the exact command being executed
    cmd = [PHONEINFOGA_CMD, "scan", "-n", num]
    logger.info(f"[phoneinfoga-DEBUG] Executing command: {cmd}")
    
    result = _conda(
        cmd,
        timeout=TIMEOUT_LONG,
    )
    
    if result.get("returncode") == 0 and result.get("stdout"):
        output = result["stdout"]
        parsed = _parse_phoneinfoga_output(output)
        
        if parsed:
            return {
                "tool": "phoneinfoga",
                "status": "done",
                "raw_data": parsed,
                "found": len(parsed) > 0,
            }
    
    return {
        "tool": "phoneinfoga",
        "status": "error",
        "error": result.get("error") or result.get("stderr") or "No output",
        "found": False,
        "raw_data": result,
    }


def _extract_phone_geo(data: dict) -> dict:
    """Extract geolocation from phoneinfoga data."""
    try:
        if data.get("country"):
            return {
                "country": data.get("country"),
                "carrier": data.get("carrier"),
                "line_type": data.get("lineType"),
                "country_code": data.get("countryCode"),
            }
    except Exception:
        pass
    return None


def run_spiderfoot(target: str) -> dict:
    """Call SpiderFoot REST API (must be running on :5001)."""
    import httpx
    try:
        with httpx.Client(timeout=30.0) as client:
            # Start a new scan
            r = client.post("http://localhost:5001/startscan", data={
                "scanname": f"osint-{target[:20]}",
                "scantarget": target,
                "modulelist": "sfp_phone,sfp_whois,sfp_dnsresolve",
                "typelist": "",
                "usecase": "all",
            })
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        return {"error": f"SpiderFoot API unavailable: {exc}"}


def run_maigret(target: str) -> dict:
    """Run maigret for username/phone lookup — outputs JSON."""
    result = _conda(
        ["maigret", target, "-J", "simple", "--no-color", "--top-sites", "500",
         "--timeout", "15"],
        timeout=TIMEOUT_EXTRA,
        cwd=str(PENTEST_DIR / "maigret"),
    )
    if result.get("returncode") == 0 and result.get("stdout"):
        try:
            # Maigret prints progress bars/banners before the JSON document —
            # extract the JSON block by line, never by first '{'/'[' char.
            stdout = _strip_banner(result.get("stdout", ""))
            json_str = _extract_json_block(stdout)

            if json_str is not None:
                raw_data = json.loads(json_str)
                
                # Apply false positive filter via FusionEngine
                from .fusion_engine import FusionEngine
                filtered_data = FusionEngine.filter_maigret_results(raw_data)
                
                # Count reduction
                original_count = len(raw_data)
                filtered_count = len(filtered_data)
                logger.info(f"Maigret: {original_count} → {filtered_count} after filtering (removed {original_count - filtered_count} false positives)")
                
                # Return filtered results with metadata
                return {
                    "filtered_results": filtered_data,
                    "original_count": original_count,
                    "filtered_count": filtered_count
                }
        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse Maigret JSON: {e}, stdout length: {len(result.get('stdout', ''))}")
    
    return result


def run_holehe(target: str) -> dict:
    """Run Holehe directly from the authorized local source tree."""
    result = _source_cli(
        PENTEST_DIR / "holehe",
        "holehe",
        [target, "--only-used", "--no-color", "--no-clear", "-T", "10"],
        timeout=TIMEOUT_DEFAULT,
    )
    # Parse output lines like: [+] twitter.com - Registered.
    output = _strip_banner(result.get("stdout", ""))
    lines = output.splitlines()
    found = _positive_result_lines(output, "[+] Email used")
    not_found = [
        line.strip()
        for line in lines
        if line.strip().startswith("[-] ")
        and line.strip() != "[-] Email not used"
    ]
    payload = {
        "raw": output,
        "found": found,
        "not_found": not_found,
        "total_found": len(found),
        "returncode": result.get("returncode"),
    }
    if result.get("error") or result.get("returncode") not in (None, 0):
        payload["error"] = result.get("error") or result.get("stderr") or "Holehe failed"
    return payload


def run_ignorant(target: str) -> dict:
    """Run Ignorant directly from source with a parsed international number."""
    try:
        import phonenumbers
        parsed = phonenumbers.parse(target, None)
        country_code = f"+{parsed.country_code}"
        national_number = str(parsed.national_number)
    except Exception as exc:
        return {"error": f"invalid international phone number: {exc}", "returncode": -1}

    result = _source_cli(
        PENTEST_DIR / "ignorant",
        "ignorant",
        [
            country_code,
            national_number,
            "--only-used",
            "--no-color",
            "--no-clear",
            "-T",
            "10",
        ],
        timeout=TIMEOUT_DEFAULT,
    )
    found = _positive_result_lines(
        _strip_banner(result.get("stdout", "")),
        "[+] Phone number used",
    )
    payload = {
        "raw": _strip_banner(result.get("stdout", "")),
        "found": found,
        "total_found": len(found),
        "returncode": result.get("returncode"),
    }
    if result.get("error") or result.get("returncode") not in (None, 0):
        payload["error"] = result.get("error") or result.get("stderr") or "Ignorant failed"
    return payload


def run_theharvester(target: str) -> dict:
    """Run theHarvester for domain/email harvesting."""
    result = _conda(
        [
            "python3", str(PENTEST_DIR / "theHarvester" / "theHarvester.py"),
            "-d", target, "-b", "bing,duckduckgo,yahoo",
            "-l", "100", "--json",
        ],
        timeout=TIMEOUT_LONG,
        cwd=str(PENTEST_DIR / "theHarvester"),
    )
    if result.get("stdout"):
        try:
            # Try to extract JSON block from output
            stdout = result["stdout"]
            start = stdout.find("{")
            end = stdout.rfind("}") + 1
            if start >= 0 and end > start:
                return json.loads(stdout[start:end])
        except json.JSONDecodeError:
            pass
    return result


def run_recon_ng(target: str) -> dict:
    """Run recon-ng non-interactively via --commands flag."""
    commands = (
        f"workspaces create osint_{target[:10]};"
        f"modules load recon/domains-hosts/bing_domain_api;"
        f"options set SOURCE {target};"
        "run; exit"
    )
    result = _conda(
        ["python3", str(PENTEST_DIR / "recon-ng" / "recon-ng"),
         "--commands", commands],
        timeout=TIMEOUT_LONG,
        cwd=str(PENTEST_DIR / "recon-ng"),
    )
    return result


def run_social_analyzer(target: str) -> dict:
    """Run social-analyzer for username/profile detection."""
    result = _conda(
        [
            "python3", "-m", "social-analyzer",
            "--username", target,
            "--metadata", "--extract",
            "--output", "json",
        ],
        timeout=TIMEOUT_LONG,
        cwd=str(PENTEST_DIR / "social-analyzer"),
    )
    if result.get("stdout"):
        try:
            return json.loads(result["stdout"])
        except json.JSONDecodeError:
            pass
    return result


def run_searchphone(target: str) -> dict:
    """Run SearchPhone for phone-number based social network search.

    Upstream ``search_phone.py`` is interactive (``input()`` prompts) and has
    no ``-p`` CLI flag, so it is driven through ``PhoneOSINT`` directly here.
    The region defaults to the one derived from the international number
    instead of the upstream Peruvian default.
    """
    script = (
        "import sys, json\n"
        "sys.path.insert(0, {srcdir!r})\n"
        "from search_phone import PhoneOSINT\n"
        "import phonenumbers\n"
        "number = {target!r}\n"
        "region = phonenumbers.region_code_for_number(\n"
        "    phonenumbers.parse(number, None)) or 'ZZ'\n"
        "analyzer = PhoneOSINT()\n"
        "analyzer.analyze_phone(number, region.lower())\n"
        "print('@@JSON@@')\n"
        "print(json.dumps(analyzer.results, default=str))\n"
    ).format(srcdir=str(PENTEST_DIR / "SearchPhone"), target=target)
    result = _conda(
        ["python3", "-c", script],
        timeout=TIMEOUT_LONG,
        cwd=str(PENTEST_DIR / "SearchPhone"),
    )
    stdout = _strip_banner(result.get("stdout", ""))
    if result.get("returncode") == 0 and "@@JSON@@" in stdout:
        json_part = stdout.split("@@JSON@@", 1)[1].strip()
        try:
            results = json.loads(json_part)
        except json.JSONDecodeError:
            results = {"raw": json_part}
        phone_info = results.get("phone_info") or {}
        hits = sum(
            len(results.get(source) or [])
            for source in ("google", "duckduckgo", "reddit", "github")
            if isinstance(results.get(source), list)
        )
        return {
            "tool": "searchphone",
            "status": "done",
            "raw_data": results,
            "country": phone_info.get("country"),
            "carrier": phone_info.get("carrier"),
            "timezone": phone_info.get("timezone"),
            "found": hits > 0,
            "total_found": hits,
            "returncode": 0,
        }
    return {
        "tool": "searchphone",
        "status": "error",
        "error": result.get("error") or result.get("stderr")
        or "SearchPhone produced no structured output",
        "raw_data": {"stdout": stdout, "returncode": result.get("returncode")},
        "found": False,
        "total_found": 0,
        "returncode": result.get("returncode"),
    }


def run_digi_netra(target: str) -> dict:
    """Run DIGI-NETRA for network & domain intelligence."""
    result = _conda(
        ["python3", str(PENTEST_DIR / "DIGI-NETRA" / "digi-netra.py"),
         target],
        timeout=TIMEOUT_DEFAULT,
        cwd=str(PENTEST_DIR / "DIGI-NETRA"),
    )
    return result


def run_detectdee(target: str) -> dict:
    """Run the installed DetectDee ``detect`` command for a username."""
    tool_dir = PENTEST_DIR / "DetectDee"
    binary = tool_dir / "detectdee"
    if not binary.exists():
        return {"error": "DetectDee binary is not compiled", "returncode": -1}

    runtime_dir = Path(__file__).resolve().parents[2] / "data" / "tool_runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    output_path = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="detectdee_",
            suffix=".txt",
            dir=runtime_dir,
            delete=False,
        ) as output_file:
            output_path = Path(output_file.name)

        proc = subprocess.run(
            [
                str(binary), "detect", "-n", target,
                "--timeout", "10", "--retry", "1",
                "--output", str(output_path),
            ],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_DEFAULT,
            cwd=tool_dir,
        )
        result_text = output_path.read_text(errors="replace") if output_path.exists() else ""
        result = {
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "returncode": proc.returncode,
            "results": result_text,
        }
        if proc.returncode != 0:
            result["error"] = proc.stderr.strip() or proc.stdout.strip() or "DetectDee failed"
        return result
    except subprocess.TimeoutExpired:
        return {"error": f"DetectDee timeout after {TIMEOUT_DEFAULT}s", "returncode": -1}
    except Exception as exc:
        return {"error": str(exc), "returncode": -1}
    finally:
        if output_path is not None:
            output_path.unlink(missing_ok=True)


# ─── Legacy dispatcher ────────────────────────────────────────────────────────

_LEGACY_RUNNERS = {
    "phoneinfoga":     run_phoneinfoga,
    "spiderfoot":      run_spiderfoot,
    "maigret":         run_maigret,
    "holehe":          run_holehe,
    "ignorant":        run_ignorant,
    "theharvester":    run_theharvester,
    "recon-ng":        run_recon_ng,
    "social-analyzer": run_social_analyzer,
    "searchphone":     run_searchphone,
    "digi-netra":      run_digi_netra,
    "detectdee":       run_detectdee,
}


def run_tool(tool_name: str, target: str, target_type: str = "phone") -> dict:
    """
    Dispatch to the right runner — checks new tools first, falls back to legacy.
    Raises ValueError for unknown tool names.
    """
    # Lazy import to avoid circular dependency
    from .new_tools import is_new_tool, run_new_tool

    name = tool_name.lower()

    if is_new_tool(name):
        logger.info(f"[{tool_name}] (new) target={target!r} type={target_type}")
        return run_new_tool(name, target)

    runner = _LEGACY_RUNNERS.get(name)
    if not runner:
        available = list(_LEGACY_RUNNERS.keys())
        raise ValueError(f"Unknown tool: {tool_name}. Available: {available}")

    logger.info(f"[{tool_name}] target={target!r} type={target_type}")
    return runner(target)
