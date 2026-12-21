import spatialDDL from '../../oracle_schema.sql?raw'
import businessDDL from '../../xiu_platform_schema.sql?raw'

export const sections = {
  s2: [
    ['空间要素', ['SERVICE_AREA', 'OPC_COMPANY', 'CUSTOMER']],
    ['产品与订单', ['AI_PRODUCT', 'PRODUCT_AREA', 'AI_ORDER', 'ORDER_RECEIPT']],
    ['只读视图', ['ORDER_DETAIL_V']],
  ],
  xiu: [
    ['账号与企业', ['USER_ACCOUNT', 'COMPANY', 'COMPANY_MEMBER', 'DEVELOPER_PROFILE']],
    ['需求与建模', ['BUSINESS_MODEL', 'REQUIREMENT']],
    ['项目与交付', ['PROJECT', 'EXECUTION_RECORD', 'DELIVERABLE', 'VALIDATION_RECORD']],
    ['社区交流', ['COMMUNITY_POST', 'POST_COMMENT']],
    ['模板交易', ['TEMPLATE', 'TEMPLATE_VERSION', 'TEMPLATE_ORDER']],
  ],
}
const names = {
  S2_SERVICE_AREA: '服务区域', S2_OPC_COMPANY: '服务企业', S2_CUSTOMER: '客户',
  S2_AI_PRODUCT: 'AI 产品', S2_PRODUCT_AREA: '产品覆盖区域', S2_AI_ORDER: '产品订单',
  S2_ORDER_RECEIPT: '订单回执', S2_ORDER_DETAIL_V: '订单明细',
  XIU_USER_ACCOUNT: '用户账号', XIU_COMPANY: '企业信息', XIU_COMPANY_MEMBER: '企业成员',
  XIU_DEVELOPER_PROFILE: '开发者档案', XIU_BUSINESS_MODEL: '业务模型', XIU_REQUIREMENT: '客户需求',
  XIU_PROJECT: '项目', XIU_EXECUTION_RECORD: '执行记录', XIU_DELIVERABLE: '交付成果',
  XIU_VALIDATION_RECORD: '验收记录', XIU_COMMUNITY_POST: '社区帖子', XIU_POST_COMMENT: '帖子评论',
  XIU_TEMPLATE: '模板', XIU_TEMPLATE_VERSION: '模板版本', XIU_TEMPLATE_ORDER: '模板订单',
}
export const label = name => names[name] || name
export function glyph(name) {
  if (name.endsWith('_V')) return 'view'
  if (/AREA/.test(name)) return 'map'
  if (/CUSTOMER|USER|MEMBER|PROFILE/.test(name)) return 'person'
  if (/COMPANY/.test(name)) return 'building'
  if (/ORDER|RECEIPT|RECORD|REQUIREMENT/.test(name)) return 'file'
  if (/MODEL|PROJECT/.test(name)) return 'model'
  if (/PRODUCT|TEMPLATE|DELIVERABLE/.test(name)) return 'box'
  return 'table'
}

// The catalog response omits inbound keys. Read the two project DDLs bundled by Vite.
export function readRelations(ddl) {
  const result = []
  const source = ddl.replace(/--[^\n]*/g, '').toUpperCase()
  for (const [, child, body] of source.matchAll(/CREATE\s+TABLE\s+(\w+)\s*\(([\s\S]*?)\)\s*;/g)) {
    for (const [, columns, parent, target] of body.matchAll(/FOREIGN\s+KEY\s*\(([^)]+)\)\s*REFERENCES\s+(\w+)\s*\(([^)]+)\)/g)) {
      result.push({ child, parent, columns: columns.split(',').map(s => s.trim()), target: target.split(',').map(s => s.trim()) })
    }
  }
  return result
}
export const relations = readRelations(spatialDDL + '\n' + businessDDL)
export function catalogRelations(tables) {
  if (tables.some(t => t.columns && !t.foreign_keys)) return relations
  return tables.flatMap(t => (t.foreign_keys || []).map(fk => ({
    child: t.name, parent: fk.ref_table, columns: fk.columns, target: fk.ref_columns,
    one: [t.primary_key, ...(t.unique_constraints || []).map(c => c.columns)]
      .some(key => key.length === fk.columns.length && key.every(col => fk.columns.includes(col)))
  })))
}
