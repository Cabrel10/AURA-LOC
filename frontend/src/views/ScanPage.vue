<template>
  <div class="scan-page">
    <!-- Header -->
    <div class="scan-header card elevated mb-8">
      <div>
        <h2>🔍 Scanner OSINT</h2>
        <p class="subtitle">Localiser un numéro, email, username ou domaine</p>
      </div>
      <div class="header-stats">
        <div class="stat">
          <div class="stat-label">Scans totaux</div>
          <div class="stat-value">{{ stats.total || 0 }}</div>
        </div>
        <div class="stat">
          <div class="stat-label">Complétés</div>
          <div class="stat-value">{{ stats.completed || 0 }}</div>
        </div>
      </div>
    </div>

    <!-- Main Input Section -->
    <div class="card elevated mb-8">
      <div class="input-group mb-8">
        <label>Cible à scanner</label>
        <div class="input-wrapper">
          <input 
            v-model="form.target" 
            type="text" 
            placeholder="ex: +237655091488, test@example.com, username"
            @keydown.enter="submitScan"
            :disabled="isScanning"
          />
          <span class="input-hint" v-if="form.target">{{ getTargetTypeHint(form.target) }}</span>
        </div>
      </div>

      <!-- Type Selection -->
      <div class="input-group mb-8">
        <label>Type de cible</label>
        <div class="type-selector flex gap-2">
          <button 
            v-for="type in ['phone', 'email', 'username', 'domain']"
            :key="type"
            @click="form.target_type = type"
            :class="['type-btn', { active: form.target_type === type }]"
            :disabled="isScanning"
          >
            <span class="icon">{{ typeIcons[type] }}</span>
            <span>{{ typeLabels[type] }}</span>
          </button>
        </div>
      </div>

      <!-- Tools Selection -->
      <div class="input-group mb-8">
        <div class="flex-between">
          <label>Outils OSINT</label>
          <button class="btn-link" @click="toggleAllTools" :disabled="isScanning">
            {{ form.tools.length === availableTools.length ? 'Déselectionner tout' : 'Tout sélectionner' }}
          </button>
        </div>
        <div class="tools-grid">
          <label v-for="tool in availableTools" :key="tool" class="tool-checkbox">
            <input 
              type="checkbox" 
              :value="tool" 
              v-model="form.tools"
              :disabled="isScanning"
            />
            <span class="checkbox-label">{{ tool }}</span>
            <span class="tool-status" :class="getToolStatus(tool)"></span>
          </label>
        </div>
      </div>

      <!-- Options -->
      <div class="input-group mb-8">
        <label class="checkbox">
          <input v-model="form.enable_geolocation" type="checkbox" :disabled="isScanning" />
          <span>Activer géolocalisation</span>
        </label>
      </div>

      <!-- Action Buttons -->
      <div class="action-buttons flex gap-4">
        <button 
          @click="submitScan" 
          class="btn btn-primary"
          :disabled="!form.target || form.tools.length === 0 || isScanning"
        >
          <span v-if="!isScanning" class="icon">🚀</span>
          <span v-else class="spinner"></span>
          {{ isScanning ? 'Scan en cours...' : 'Lancer le scan' }}
        </button>
        <button 
          v-if="lastJobId" 
          @click="goToJob" 
          class="btn btn-secondary"
          :disabled="isScanning"
        >
          📊 Voir le dernier job (#{{ lastJobId }})
        </button>
      </div>
    </div>

    <!-- Presets -->
    <div class="presets-section mb-8">
      <h3>⚡ Profils rapides</h3>
      <div class="presets-grid">
        <button 
          v-for="preset in presets" 
          :key="preset.name"
          @click="applyPreset(preset)"
          class="preset-card card"
          :disabled="isScanning"
        >
          <div class="preset-icon">{{ preset.icon }}</div>
          <div class="preset-info">
            <div class="preset-name">{{ preset.name }}</div>
            <div class="preset-desc">{{ preset.tools.length }} outils</div>
          </div>
        </button>
      </div>
    </div>

    <!-- Results Display -->
    <div v-if="currentJob" class="results-section">
      <div class="card elevated">
        <div class="result-header">
          <div>
            <h3>📋 Résultats du scan</h3>
            <p class="subtitle">Job #{{ currentJob.job_id }} - {{ currentJob.target }}</p>
          </div>
          <span :class="['badge', `badge-${currentJob.status}`]">{{ currentJob.status }}</span>
        </div>

        <!-- Progress -->
        <div class="progress-section mt-8 mb-8">
          <div class="flex-between mb-4">
            <span>Progression</span>
            <span>{{ currentJob.tools_done }}/{{ currentJob.tools_total }}</span>
          </div>
          <div class="progress-bar">
            <div class="progress-fill" :style="{ width: progressPercent + '%' }"></div>
          </div>
        </div>

        <!-- Geolocation -->
        <div v-if="currentJob.fused_geo" class="geo-section card mb-8">
          <h4>📍 Géolocalisation</h4>
          <div class="grid-3 mt-4">
            <div class="geo-item">
              <div class="label">Latitude</div>
              <div class="value">{{ currentJob.fused_geo.latitude?.toFixed(5) }}°</div>
            </div>
            <div class="geo-item">
              <div class="label">Longitude</div>
              <div class="value">{{ currentJob.fused_geo.longitude?.toFixed(5) }}°</div>
            </div>
            <div class="geo-item">
              <div class="label">Précision</div>
              <div class="value">±{{ currentJob.fused_geo.precision_meters }}m</div>
            </div>
          </div>
          <a 
            v-if="mapsUrl" 
            :href="mapsUrl" 
            target="_blank" 
            class="btn btn-primary mt-8"
          >
            🗺️ Ouvrir dans Google Maps
          </a>
        </div>

        <!-- Tools Results -->
        <div class="tools-section">
          <h4>🔧 Résultats par outil</h4>
          <div class="tools-list mt-4">
            <div v-for="tool in jobTools" :key="tool.tool" class="tool-result card">
              <div class="flex-between">
                <div class="flex gap-2 align-center">
                  <span class="tool-name">{{ tool.tool }}</span>
                  <span :class="['badge', `badge-${tool.status}`]">{{ tool.status }}</span>
                </div>
                <div class="tool-meta">
                  <span v-if="tool.duration_s" class="meta">⏱️ {{ tool.duration_s }}s</span>
                  <span v-if="tool.confidence" class="meta">📊 {{ tool.confidence }}%</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Recent Scans -->
    <div v-if="recentScans.length > 0" class="recent-section">
      <h3>📚 Scans récents</h3>
      <div class="recent-list">
        <div 
          v-for="scan in recentScans.slice(0, 5)" 
          :key="scan.job_id"
          @click="selectJob(scan.job_id)"
          class="recent-item card"
          :class="{ active: currentJob?.job_id === scan.job_id }"
        >
          <div class="flex-between">
            <div>
              <div class="recent-target">{{ scan.target }}</div>
              <div class="recent-type">{{ scan.target_type }}</div>
            </div>
            <div class="flex gap-4 align-center">
              <span :class="['badge', `badge-${scan.status}`]">{{ scan.status }}</span>
              <span class="arrow">→</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Error Message -->
    <div v-if="error" class="card error-box mt-8">
      <span class="icon">⚠️</span>
      <span>{{ error }}</span>
      <button @click="error = ''" class="btn-close">✕</button>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useOsintStore } from '@/stores/osint'

const store = useOsintStore()

// State
const form = ref({
  target: '',
  target_type: 'phone',
  tools: ['ignorant', 'phoneinfoga', 'maigret'],
  enable_geolocation: true
})

const isScanning = ref(false)
const error = ref('')
const currentJob = ref(null)
const lastJobId = ref(null)
const mapsUrl = ref('')
const recentScans = ref([])
const stats = ref({ total: 0, completed: 0 })

// Constants
const typeIcons = {
  phone: '📱',
  email: '📧',
  username: '👤',
  domain: '🌐'
}

const typeLabels = {
  phone: 'Numéro',
  email: 'Email',
  username: 'Utilisateur',
  domain: 'Domaine'
}

const availableTools = [
  'ignorant', 'phoneinfoga', 'maigret', 'holehe',
  'theharvester', 'spiderfoot', 'recon-ng', 'social-analyzer',
  'searchphone', 'digi-netra', 'detectdee', 'cb-phonehunter',
  'telespotter', 'blackbird', 'ghostintel'
]

const presets = [
  {
    name: 'Téléphone complet',
    icon: '📱',
    type: 'phone',
    tools: ['phoneinfoga', 'ignorant', 'telespotter', 'cb-phonehunter']
  },
  {
    name: 'Email rapide',
    icon: '📧',
    type: 'email',
    tools: ['holehe', 'theharvester']
  },
  {
    name: 'Utilisateur',
    icon: '👤',
    type: 'username',
    tools: ['maigret', 'social-analyzer', 'detectdee']
  },
  {
    name: 'Domaine complet',
    icon: '🌐',
    type: 'domain',
    tools: ['theharvester', 'spiderfoot', 'recon-ng']
  }
]

// Computed
const progressPercent = computed(() => {
  if (!currentJob.value) return 0
  return Math.round((currentJob.value.tools_done / currentJob.value.tools_total) * 100)
})

const jobTools = computed(() => {
  if (!currentJob.value) return []
  return currentJob.value.tools || []
})

// Methods
function getTargetTypeHint(target) {
  if (target.startsWith('+') || /^\d{10,}$/.test(target)) {
    form.value.target_type = 'phone'
    return '📱 Détecté: Numéro'
  }
  if (target.includes('@')) {
    form.value.target_type = 'email'
    return '📧 Détecté: Email'
  }
  if (target.includes('.')) {
    form.value.target_type = 'domain'
    return '🌐 Détecté: Domaine'
  }
  form.value.target_type = 'username'
  return '👤 Détecté: Utilisateur'
}

function getToolStatus(tool) {
  if (form.tools.value.includes(tool)) return 'selected'
  return 'available'
}

function toggleAllTools() {
  if (form.value.tools.length === availableTools.length) {
    form.value.tools = []
  } else {
    form.value.tools = [...availableTools]
  }
}

function applyPreset(preset) {
  form.value.target_type = preset.type
  form.value.tools = preset.tools
}

async function submitScan() {
  if (!form.value.target || form.value.tools.length === 0) {
    error.value = 'Veuillez entrer une cible et sélectionner au moins un outil'
    return
  }

  isScanning.value = true
  error.value = ''

  try {
    const response = await fetch('http://localhost:8090/api/scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(form.value)
    })

    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    
    const data = await response.json()
    lastJobId.value = data.job_id
    
    // Start polling
    pollJobStatus(data.job_id)
  } catch (e) {
    error.value = `Erreur: ${e.message}`
    isScanning.value = false
  }
}

async function pollJobStatus(jobId) {
  const maxAttempts = 60
  let attempts = 0

  const poll = setInterval(async () => {
    attempts++
    
    try {
      const response = await fetch(`http://localhost:8090/api/scan/${jobId}`)
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      
      currentJob.value = await response.json()
      
      // Get Google Maps URL if completed
      if (currentJob.value.status === 'completed' && !mapsUrl.value) {
        const mapsResponse = await fetch(`http://localhost:8090/api/scan/google-maps/${jobId}`)
        if (mapsResponse.ok) {
          const mapsData = await mapsResponse.json()
          mapsUrl.value = mapsData.url
        }
      }
      
      if (currentJob.value.status === 'completed' || currentJob.value.status === 'error' || attempts >= maxAttempts) {
        clearInterval(poll)
        isScanning.value = false
      }
    } catch (e) {
      console.error('Poll error:', e)
      if (attempts >= maxAttempts) {
        clearInterval(poll)
        isScanning.value = false
        error.value = 'Timeout du scan'
      }
    }
  }, 2000)
}

async function selectJob(jobId) {
  try {
    const response = await fetch(`http://localhost:8090/api/scan/${jobId}`)
    if (response.ok) {
      currentJob.value = await response.json()
      
      // Get Google Maps URL if has geo
      if (currentJob.value.fused_geo) {
        const mapsResponse = await fetch(`http://localhost:8090/api/scan/google-maps/${jobId}`)
        if (mapsResponse.ok) {
          const mapsData = await mapsResponse.json()
          mapsUrl.value = mapsData.url
        }
      }
    }
  } catch (e) {
    error.value = `Erreur: ${e.message}`
  }
}

function goToJob() {
  if (lastJobId.value) {
    selectJob(lastJobId.value)
  }
}

// Init
onMounted(async () => {
  await store.loadStats()
  stats.value = store.stats
  
  // Load recent scans
  try {
    const response = await fetch('http://localhost:8090/api/results?page=1&per_page=10')
    if (response.ok) {
      const data = await response.json()
      recentScans.value = data.items || []
    }
  } catch (e) {
    console.log('Could not load recent scans')
  }
})
</script>

<style scoped>
.scan-page {
  display: grid;
  gap: 24px;
}

.scan-header {
  display: flex;
  justify-content: space-between;
  align-items: start;
}

.scan-header h2 {
  font-size: 28px;
  margin-bottom: 4px;
}

.subtitle {
  color: var(--text-secondary);
  font-size: 13px;
}

.header-stats {
  display: flex;
  gap: 24px;
}

.stat {
  text-align: right;
}

.stat-label {
  color: var(--text-secondary);
  font-size: 11px;
  text-transform: uppercase;
  margin-bottom: 4px;
}

.stat-value {
  font-size: 24px;
  font-weight: 700;
  color: var(--accent);
}

/* Input Groups */
.input-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.input-group label {
  font-weight: 600;
  font-size: 13px;
  text-transform: uppercase;
  color: var(--text-secondary);
}

.input-wrapper {
  position: relative;
}

.input-wrapper input {
  width: 100%;
  padding: 12px 14px;
  font-size: 15px;
}

.input-hint {
  position: absolute;
  right: 12px;
  top: 50%;
  transform: translateY(-50%);
  font-size: 12px;
  color: var(--accent);
  font-weight: 600;
}

/* Type Selector */
.type-selector {
  display: flex;
  gap: 8px;
}

.type-btn {
  flex: 1;
  padding: 10px;
  background: var(--bg-secondary);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text-secondary);
  cursor: pointer;
  transition: all 0.2s;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  font-weight: 600;
}

.type-btn:hover:not(:disabled) {
  border-color: var(--accent);
}

.type-btn.active {
  background: var(--bg-hover);
  border-color: var(--accent);
  color: var(--accent);
}

.type-btn .icon {
  font-size: 16px;
}

/* Tools Grid */
.tools-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 8px;
}

.tool-checkbox {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px;
  background: var(--bg-secondary);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: all 0.2s;
}

.tool-checkbox:hover input:not(:disabled) {
  cursor: pointer;
}

.tool-checkbox input {
  width: 16px;
  height: 16px;
  cursor: pointer;
  accent-color: var(--accent);
}

.tool-checkbox .checkbox-label {
  flex: 1;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.tool-status {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--text-muted);
}

.tool-status.selected {
  background: var(--success);
}

/* Action Buttons */
.action-buttons {
  display: flex;
  gap: 12px;
  margin-top: 24px;
}

.btn-link {
  background: none;
  border: none;
  color: var(--accent);
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  padding: 0;
}

.btn-link:hover {
  color: var(--accent-hover);
}

.btn-close {
  background: none;
  border: none;
  color: var(--text-secondary);
  cursor: pointer;
  font-size: 16px;
  padding: 0;
}

/* Presets */
.presets-section h3 {
  font-size: 16px;
  margin-bottom: 12px;
}

.presets-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
}

.preset-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px;
  cursor: pointer;
  transition: all 0.2s;
}

.preset-card:hover:not(:disabled) {
  border-color: var(--accent);
  transform: translateY(-2px);
}

.preset-icon {
  font-size: 28px;
}

.preset-info {
  flex: 1;
}

.preset-name {
  font-weight: 600;
  font-size: 13px;
}

.preset-desc {
  color: var(--text-secondary);
  font-size: 11px;
  margin-top: 2px;
}

/* Results */
.results-section {
  margin-top: 32px;
}

.result-header {
  display: flex;
  justify-content: space-between;
  align-items: start;
  margin-bottom: 20px;
}

.result-header h3 {
  font-size: 18px;
  margin-bottom: 4px;
}

/* Progress */
.progress-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.progress-bar {
  width: 100%;
  height: 6px;
  background: var(--bg-secondary);
  border-radius: 3px;
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background: linear-gradient(90deg, var(--accent), var(--accent-hover));
  transition: width 0.3s;
}

/* Geolocation */
.geo-section {
  background: var(--bg-secondary);
}

.geo-section h4 {
  font-size: 14px;
  margin-bottom: 12px;
}

.geo-item {
  text-align: center;
}

.geo-item .label {
  color: var(--text-secondary);
  font-size: 11px;
  text-transform: uppercase;
  margin-bottom: 4px;
}

.geo-item .value {
  font-size: 18px;
  font-weight: 700;
  color: var(--accent);
  font-family: 'Courier New', monospace;
}

/* Tools Section */
.tools-section h4 {
  font-size: 14px;
  margin-bottom: 12px;
}

.tools-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tool-result {
  padding: 12px;
  background: var(--bg-secondary);
}

.tool-name {
  font-weight: 600;
  font-size: 13px;
}

.tool-meta {
  display: flex;
  gap: 12px;
  font-size: 11px;
  color: var(--text-secondary);
}

.meta {
  display: flex;
  gap: 4px;
  align-items: center;
}

/* Recent Scans */
.recent-section h3 {
  font-size: 16px;
  margin-bottom: 12px;
}

.recent-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.recent-item {
  padding: 14px;
  cursor: pointer;
  transition: all 0.2s;
}

.recent-item:hover {
  border-color: var(--accent);
  background: var(--bg-hover);
}

.recent-item.active {
  border-color: var(--accent);
  background: var(--bg-hover);
}

.recent-target {
  font-weight: 600;
  font-size: 13px;
  margin-bottom: 4px;
  font-family: 'Courier New', monospace;
}

.recent-type {
  color: var(--text-secondary);
  font-size: 11px;
  text-transform: uppercase;
}

.arrow {
  color: var(--accent);
}

/* Error Box */
.error-box {
  background: rgba(231, 76, 60, 0.1);
  border: 1px solid rgba(231, 76, 60, 0.3);
  color: var(--error);
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px;
}

/* Responsive */
@media (max-width: 768px) {
  .scan-header {
    flex-direction: column;
  }

  .header-stats {
    width: 100%;
    justify-content: space-around;
  }

  .tools-grid {
    grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
  }

  .action-buttons {
    flex-direction: column;
  }

  .btn {
    width: 100%;
  }

  .grid-3 {
    grid-template-columns: 1fr;
  }
}
</style>
