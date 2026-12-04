/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
  /** false 时隐藏登记入口（记录由工作流动作产生，如出勤单、签署回执） */
  creatable?: boolean
  /** 执行前需要补录备注参数的动作（如填报证据需证据编号） */
  remarkActions?: string[]
  /** true 时提供备审视图，可展开证据来源 */
  expandable?: boolean
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 备审视图：证据册展开后的评估、调查发现、待核材料、出勤单与签署回执。 */
export type DossierEvidence = {
  调查编号: string
  调查地点: string
  发现内容: string
  调查日期: string
  状态: string
  已入册: boolean
  来源派单: string
}

export type DossierView = {
  证据册: EntryRow
  当前评估: EntryRow | null
  调查发现: DossierEvidence[]
  待核材料: DossierEvidence[]
  复评申请: EntryRow | null
  出勤单: EntryRow[]
  签署回执: EntryRow[]
}
