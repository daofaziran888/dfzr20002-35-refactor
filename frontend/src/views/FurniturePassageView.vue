<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>家具配置通行核验</h2>
        <p class="page-desc">
          家具配置与搭建进度共用同一份通行核验回执：门口按内道 / 外道分流，撤桌或撤回配置时让出实际不再使用的位置。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" @click="loadAll">刷新</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>

    <form class="filter-bar" @submit.prevent="loadAll">
      <label class="filter-item">
        <span>展位编号</span>
        <input v-model="boothNo" placeholder="如 BOOT-A01" data-testid="passage-booth" />
      </label>
      <button class="btn primary" data-testid="passage-query" type="submit">查询通行状态</button>
      <button class="btn" type="button" data-testid="passage-entry" @click="doEntry">现场确认进门</button>
    </form>

    <!-- 车道说明 -->
    <section class="passage-card">
      <h4>车道占用与释放去向</h4>
      <div class="lane-grid">
        <article
          v-for="(lane, key) in status?.车道说明 || {}"
          :key="key"
          class="lane-item"
          :class="lane.状态 === '占用中' ? 'lane-busy' : 'lane-free'"
        >
          <strong>{{ lane.车道 }} · {{ lane.卸货位 }}</strong>
          <span>{{ lane.状态 }}</span>
          <span v-if="lane.展位">展位 {{ lane.展位 }} / {{ lane.家具类型 }}</span>
          <span v-if="lane.释放给" class="text-success">释放给 {{ lane.释放给 }}（{{ lane.取得时段 }}）</span>
          <p class="lane-note">{{ lane.说明 }}</p>
        </article>
      </div>
    </section>

    <!-- 预约与占位 -->
    <section class="passage-card">
      <h4>预约与卸货位占位</h4>
      <table class="data-table">
        <thead>
          <tr>
            <th>家具类型</th>
            <th>数量</th>
            <th>展位</th>
            <th>车道</th>
            <th>卸货位</th>
            <th>状态</th>
            <th>占位时刻</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in status?.预约 || []" :key="item.id" :data-testid="`reservation-${item.id}`">
            <td>{{ item.家具类型 }}</td>
            <td>{{ item.数量 }}</td>
            <td>{{ item.展位 }}</td>
            <td>{{ item.车道 }}</td>
            <td>{{ item.卸货位 }}</td>
            <td>{{ item.状态 }}</td>
            <td>{{ item.占位时刻 || '—' }}</td>
            <td>
              <button
                v-if="item.状态 === '已进门'"
                class="link"
                type="button"
                @click="withdraw(item.id)"
              >
                撤回占位
              </button>
            </td>
          </tr>
          <tr v-if="!(status?.预约 || []).length">
            <td colspan="8" class="empty-state">暂无通行预约</td>
          </tr>
        </tbody>
      </table>
      <p v-if="status" class="lane-note">
        当前仍需运输：{{ status.待运输.map((item) => item.家具类型).join('、') || '无' }}
        <span v-if="status.only_cabinet" class="text-success">（仅展柜）</span>
      </p>
    </section>

    <!-- 另一组申请外道 -->
    <section class="passage-card">
      <h4>另一组申请车道</h4>
      <form class="filter-bar" @submit.prevent="doApply">
        <label class="filter-item">
          <span>申请班组</span>
          <input v-model="applyGroup" placeholder="如 B02安装组" />
        </label>
        <label class="filter-item">
          <span>车道</span>
          <select v-model="applyLaneValue">
            <option value="外道">外道</option>
            <option value="内道">内道</option>
          </select>
        </label>
        <label class="filter-item">
          <span>期望时段</span>
          <input v-model="applySlot" placeholder="如 11:00-12:00" />
        </label>
        <button class="btn primary" type="button" @click="doApply">提交申请</button>
      </form>
      <div v-if="applyResult" class="apply-result" :class="applyResult.ok ? 'text-success' : 'text-danger'">
        <strong>{{ applyResult.结果 }}</strong>：{{ applyResult.reason }}
      </div>
    </section>

    <!-- 搭建进度入口 -->
    <section class="passage-card">
      <h4>搭建进度入口（复用通行核验回执）</h4>
      <form class="filter-bar" @submit.prevent="loadGate">
        <label class="filter-item">
          <span>进度节点 ID</span>
          <input v-model="nodeId" placeholder="如 3" />
        </label>
        <button class="btn" type="button" @click="loadGate">读取回执</button>
        <button class="btn primary" type="button" @click="advanceNode">办理继续安装</button>
      </form>
      <div v-if="gatePlan?.shared_receipt" class="receipt-box">
        <p>
          回执 {{ gatePlan.shared_receipt.回执单号 }} · 通行单 {{ gatePlan.shared_receipt.通行单号 }}
          · {{ gatePlan.shared_receipt.状态 }}
        </p>
        <table class="data-table">
          <thead>
            <tr><th>车道</th><th>卸货位</th><th>班组</th><th>展位</th><th>家具</th><th>门岗动作</th></tr>
          </thead>
          <tbody>
            <tr v-for="(op, idx) in gatePlan.门口作业 || []" :key="idx">
              <td>{{ op.车道 }}</td>
              <td>{{ op.卸货位 }}</td>
              <td>{{ op.班组 }}</td>
              <td>{{ op.展位 }}</td>
              <td>{{ op.家具类型 }}</td>
              <td>{{ op.门岗动作 }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="gateResult" class="lane-note">{{ gateResult }}</p>
      </div>
      <p v-else-if="gatePlan" class="lane-note">{{ gatePlan.reason }}</p>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  applyLane,
  confirmPassageEntry,
  fetchConstructionGatePlan,
  fetchPassageStatus,
  returnOriginalReservation,
} from '@/api/exhibition-client'
import { advanceConstructionNode } from '@/api/exhibition-client'
import type {
  ConstructionGatePlan,
  LaneApplicationResult,
  PassageStatus,
} from '@/data/exhibition-types'

const boothNo = ref('BOOT-A01')
const status = ref<PassageStatus | null>(null)
const errorMessage = ref('')
const applyGroup = ref('B02安装组')
const applyLaneValue = ref('外道')
const applySlot = ref('11:00-12:00')
const applyResult = ref<LaneApplicationResult | null>(null)
const nodeId = ref('3')
const gatePlan = ref<ConstructionGatePlan | null>(null)
const gateResult = ref('')

async function loadAll() {
  errorMessage.value = ''
  try {
    status.value = await fetchPassageStatus(boothNo.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '读取失败'
  }
}

async function doEntry() {
  errorMessage.value = ''
  try {
    const result = await confirmPassageEntry(boothNo.value)
    if (!result.ok) throw new Error(result.reason)
    gateResult.value = result.receipt
      ? `通行核验完成：回执 ${result.receipt.回执单号}`
      : result.reason
    await loadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '通行核验失败'
  }
}

async function withdraw(reservationId: number) {
  errorMessage.value = ''
  try {
    // 撤销占位通过原预约发回入口：只保留继续安装的展柜。
    const tickets = status.value?.通行单 || []
    const ticketId = Number((tickets[tickets.length - 1] || {})['id'] || 0)
    if (ticketId) {
      const result = await returnOriginalReservation(ticketId)
      if (!result.ok) throw new Error(result.reason)
      gateResult.value = result.reason
    }
    await loadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '撤回失败'
  }
}

async function doApply() {
  errorMessage.value = ''
  try {
    applyResult.value = await applyLane(
      applyLaneValue.value,
      applyGroup.value,
      boothNo.value,
      applySlot.value,
    )
    await loadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '申请失败'
  }
}

async function loadGate() {
  errorMessage.value = ''
  try {
    gatePlan.value = await fetchConstructionGatePlan(Number(nodeId.value))
    gateResult.value = ''
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回执读取失败'
  }
}

async function advanceNode() {
  errorMessage.value = ''
  try {
    const result = await advanceConstructionNode(Number(nodeId.value))
    gateResult.value = result.ok ? result.reason : result.reason
    await loadGate()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '进度办理失败'
  }
}

onMounted(loadAll)
</script>

<style scoped>
.passage-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
}
.passage-card h4 { margin: 0 0 12px; }
.lane-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
.lane-item { display: flex; flex-direction: column; gap: 4px; border-radius: 6px; padding: 10px; font-size: 13px; }
.lane-busy { background: #fff7e6; }
.lane-free { background: #f6ffed; }
.lane-note { color: var(--muted); font-size: 12px; margin: 4px 0 0; }
.text-success { color: #389e0d; }
.text-danger { color: #b42318; }
.apply-result { margin-top: 8px; font-size: 13px; }
.receipt-box { margin-top: 12px; }
</style>
