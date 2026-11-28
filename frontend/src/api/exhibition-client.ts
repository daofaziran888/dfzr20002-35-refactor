/** 跨模块会展引擎 API：执行历史、配额视图、进度推进等。 */
import { request } from './client'
import type {
  ExhibitionHistory,
  QuotaSummary,
  DAGStatus,
  HandoverResult,
  PassageStatus,
  EntryResult,
  LaneApplicationResult,
  ConstructionGatePlan,
} from '@/data/exhibition-types'

const EXHIBITION_BASE = '/api/exhibition'

export async function fetchBoothHistory(boothNo: string): Promise<ExhibitionHistory> {
  const response = await request(`${EXHIBITION_BASE}/${boothNo}/history`)
  if (!response.ok) throw new Error('执行历史查询失败')
  return await response.json()
}

export async function advanceConstructionNode(nodeId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/advance/${nodeId}`, { method: 'POST' })
  return await response.json()
}

export async function fetchQuotaSummary(): Promise<QuotaSummary> {
  const response = await request(`${EXHIBITION_BASE}/quota`)
  if (!response.ok) throw new Error('配额数据读取失败')
  return await response.json()
}

export async function signoffChecklist(checklistId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/checklist/${checklistId}/signoff`, { method: 'POST' })
  return await response.json()
}

export async function confirmHandover(handoverId: number): Promise<HandoverResult> {
  const response = await request(`${EXHIBITION_BASE}/handover/${handoverId}/confirm`, { method: 'POST' })
  return await response.json()
}

export async function issueChangeOrder(changeId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/change/${changeId}/issue`, { method: 'POST' })
  return await response.json()
}

export async function fetchSafetyStatus(boothNo: string): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/safety/${boothNo}`)
  return await response.json()
}

export async function fetchDAGStatus(): Promise<DAGStatus> {
  const response = await request(`${EXHIBITION_BASE}/dag/validate`)
  return await response.json()
}

export async function fetchScheduleConflicts(): Promise<{ conflicts: Record<string, unknown>[]; count: number }> {
  const response = await request(`${EXHIBITION_BASE}/conflicts`)
  return await response.json()
}
export async function fetchPassageStatus(boothNo: string): Promise<PassageStatus> {
  const response = await request(`${EXHIBITION_BASE}/furniture/${boothNo}/passage`)
  if (!response.ok) throw new Error('通行核验状态读取失败')
  return await response.json()
}

export async function confirmPassageEntry(boothNo: string): Promise<EntryResult> {
  const response = await request(`${EXHIBITION_BASE}/furniture/${boothNo}/entry`, { method: 'POST' })
  return await response.json()
}

export async function returnOriginalReservation(ticketId: number): Promise<{ ok: boolean; reason: string; only_cabinet: boolean; remaining: unknown[] }> {
  const response = await request(`${EXHIBITION_BASE}/furniture/ticket/${ticketId}/return`, { method: 'POST' })
  return await response.json()
}

export async function applyLane(
  lane: string,
  group: string,
  boothNo: string,
  timeSlot: string,
): Promise<LaneApplicationResult> {
  const query = `group=${encodeURIComponent(group)}&booth_no=${encodeURIComponent(boothNo)}&time_slot=${encodeURIComponent(timeSlot)}`
  const response = await request(`${EXHIBITION_BASE}/furniture/lane/${encodeURIComponent(lane)}/apply?${query}`, { method: 'POST' })
  return await response.json()
}

export async function fetchConstructionGatePlan(nodeId: number): Promise<ConstructionGatePlan> {
  const response = await request(`${EXHIBITION_BASE}/advance/${nodeId}/gate-plan`)
  return await response.json()
}
