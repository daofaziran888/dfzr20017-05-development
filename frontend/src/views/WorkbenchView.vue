<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button
          v-if="meta.creatable !== false"
          class="btn primary"
          data-testid="open-create"
          type="button"
          @click="openCreate"
        >
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-if="meta.expandable"
              class="link"
              type="button"
              :data-testid="`view-${row.id}`"
              @click="openView(row)"
            >
              备审视图
            </button>
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="viewData" class="modal-backdrop" data-testid="dossier-view">
      <div class="modal dossier-view">
        <h3>备审视图：{{ viewData.证据册.登记编号 }}（{{ viewData.证据册.材料轮次 || '未汇编' }}）</h3>

        <section class="view-section">
          <h4>当前所用评估</h4>
          <p v-if="viewData.当前评估">
            {{ viewData.当前评估.登记编号 }}｜{{ viewData.当前评估.濒危等级 }}｜{{ viewData.当前评估.评估依据 }}｜{{ viewData.当前评估.评估日期 }}
          </p>
          <p v-else>暂无已确认评估</p>
        </section>

        <section class="view-section">
          <h4>调查发现（已确认，可入册签署）</h4>
          <table class="data-table">
            <thead>
              <tr><th>调查编号</th><th>调查地点</th><th>发现内容</th><th>来源派单</th><th>已入册</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in viewData.调查发现" :key="item.调查编号">
                <td>{{ item.调查编号 }}</td>
                <td>{{ item.调查地点 }}</td>
                <td>{{ item.发现内容 }}</td>
                <td>{{ item.来源派单 }}</td>
                <td>{{ item.已入册 ? '是' : '否' }}</td>
              </tr>
              <tr v-if="!viewData.调查发现.length">
                <td colspan="5" class="empty-state">暂无已确认调查发现</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="view-section">
          <h4>待核材料（未确认，仅展示不入册）</h4>
          <table class="data-table">
            <thead>
              <tr><th>调查编号</th><th>调查地点</th><th>发现内容</th><th>状态</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in viewData.待核材料" :key="item.调查编号">
                <td>{{ item.调查编号 }}</td>
                <td>{{ item.调查地点 }}</td>
                <td>{{ item.发现内容 }}</td>
                <td>{{ item.状态 }}</td>
              </tr>
              <tr v-if="!viewData.待核材料.length">
                <td colspan="4" class="empty-state">暂无待核材料</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="view-section">
          <h4>关联出勤单</h4>
          <table class="data-table">
            <thead>
              <tr><th>登记编号</th><th>目的库房</th><th>取样用途</th><th>出勤日期</th><th>状态</th></tr>
            </thead>
            <tbody>
              <tr v-for="row in viewData.出勤单" :key="String(row.id)">
                <td>{{ row.登记编号 }}</td>
                <td>{{ row.目的库房 }}</td>
                <td>{{ row.取样用途 }}</td>
                <td>{{ row.出勤日期 }}</td>
                <td>{{ row.status }}</td>
              </tr>
              <tr v-if="!viewData.出勤单.length">
                <td colspan="5" class="empty-state">暂无出勤单</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="view-section">
          <h4>签署回执</h4>
          <table class="data-table">
            <thead>
              <tr><th>回执编号</th><th>签署专家</th><th>签署时间</th><th>状态</th></tr>
            </thead>
            <tbody>
              <tr v-for="row in viewData.签署回执" :key="String(row.id)">
                <td>{{ row.登记编号 }}</td>
                <td>{{ row.签署专家 }}</td>
                <td>{{ row.签署时间 }}</td>
                <td>{{ row.status }}</td>
              </tr>
              <tr v-if="!viewData.签署回执.length">
                <td colspan="4" class="empty-state">暂无签署回执</td>
              </tr>
            </tbody>
          </table>
        </section>

        <div class="page-actions">
          <button class="btn" type="button" data-testid="close-view" @click="viewData = null">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  fetchDossierView,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { DossierView, EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const viewData = ref<DossierView | null>(null)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  let remark: string | undefined
  if (meta.remarkActions?.includes(action)) {
    const input = window.prompt(`请输入${action}所需的证据编号（调查登记编号）`)
    if (input === null) return
    remark = input.trim()
  }
  try {
    const result = await applyAction(meta.key, Number(row.id), action, remark)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function openView(row: EntryRow) {
  errorMessage.value = ''
  try {
    viewData.value = await fetchDossierView(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '备审视图读取失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
