/** 会展引擎专用类型 */

export interface EventRecord {
  id: number
  timestamp: number
  module: string
  entry_id: number
  action: string
  before: Record<string, unknown> | null
  after: Record<string, unknown> | null
  extra: Record<string, unknown>
}

export interface SafetyStatus {
  ok: boolean
  reason: string
  total_inspections: number
  failed_inspections: Record<string, unknown>[]
}

export interface ElectricalQuota {
  booth_no: string
  design_load: number
  total_circuit_power: number
  over_draw: number
  circuits: Record<string, unknown>[]
}

export interface ExhibitionHistory {
  booth_no: string
  booth: Record<string, unknown> | null
  design: Record<string, unknown> | null
  events: EventRecord[]
  event_count: number
  current_safety: SafetyStatus
  current_electrical: { ok: boolean; reason: string; quota: ElectricalQuota }
  schedule_conflicts: Record<string, unknown>[]
}

export interface QuotaItem {
  venue: string
  venue_id: number
  ok: boolean
  reason: string
  quota: Record<string, unknown>
}

export interface PowerQuotaItem {
  ok: boolean
  reason: string
  quota: ElectricalQuota
}

export interface ScheduleConflict {
  transport_id: number
  exhibit: string
  arrival: string
  schedule_id: number
  event: string
  setup_start: string
  conflict: string
}

export interface QuotaSummary {
  area_quotas: QuotaItem[]
  power_quotas: PowerQuotaItem[]
  schedule_conflicts: ScheduleConflict[]
  schedule_conflict_count: number
  dag_cycle: string[] | null
  dag_ok: boolean
  overall_ok: boolean
}

export interface DAGStatus {
  cycle: string[] | null
  has_cycle: boolean
  topological_order: string[]
  node_count: number
}

export interface HandoverResult {
  ok: boolean
  reason: string
  handover?: Record<string, unknown>
  validation?: Record<string, unknown>
}
/** 家具配置通行核验（家具配置 / 搭建进度两个入口共用） */
export interface PassageReservation {
  id: number
  通行单号: string
  申请班组: string
  家具类型: string
  数量: number
  展位: string
  车道: string
  卸货位: string
  预约时段: string
  状态: string
  家具登记编号: string
  占位时刻: string
  撤回时刻: string
}

export interface LaneExplanation {
  车道: string
  卸货位: string
  状态: string
  展位: string
  家具类型: string
  家具登记编号: string
  班组: string
  通行单号: string
  释放给: string
  取得时段?: string
  说明: string
}

export interface PassageOccupancyEntry {
  卸货位: string
  展位: string
  家具类型: string
  家具登记编号: string
  数量: number
  班组: string
  通行单号: string
  占位时刻: string
  释放时刻: string
  释放原因: string
  释放给: string
}

export interface LoadingBayView {
  ok: boolean
  卸货位: Record<string, unknown>
  占用: boolean
  当前占位: Record<string, unknown> | null
  冲突: string[]
  历史占位: PassageOccupancyEntry[]
}

export interface PassageStatus {
  ok: boolean
  展位: string
  通行单: Record<string, unknown>[]
  预约: PassageReservation[]
  待运输: PassageReservation[]
  only_cabinet: boolean
  卸货位占位: LoadingBayView[]
  车道说明: Record<string, LaneExplanation>
}

export interface GateOperation {
  车道: string
  卸货位: string
  班组: string
  展位: string
  家具类型: string
  家具登记编号: string
  门岗动作: string
  预约时段: string
}

export interface PassageReceipt {
  回执单号: string
  通行单号: string
  目标展位: string
  申请班组: string
  关联进度节点: string
  状态: string
  车道分配: Record<string, Record<string, unknown>[]>
  门口作业: GateOperation[]
  说明: string
}

export interface EntryResult {
  ok: boolean
  idempotent?: boolean
  reason: string
  receipt?: PassageReceipt
  lanes?: Record<string, Record<string, unknown>>
  车道说明?: Record<string, LaneExplanation>
}

export interface LaneApplicationResult {
  ok: boolean
  conflict?: boolean
  结果: string
  reason: string
  车道: string
  卸货位: string
  取得时段?: string
  释放给?: string
  申请?: Record<string, unknown>
  车道说明?: LaneExplanation
}

export interface ConstructionGatePlan {
  ok: boolean
  required: boolean
  reason: string
  门口作业?: GateOperation[]
  车道说明?: Record<string, LaneExplanation>
  shared_receipt?: PassageReceipt
  外道申请?: Record<string, unknown> | null
  待运输?: PassageReservation[]
}
