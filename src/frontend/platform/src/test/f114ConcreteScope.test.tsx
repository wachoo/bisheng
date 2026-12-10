import { beforeEach,expect,it,vi } from 'vitest'
import { acceptManagementScope,managementRequestScope,requiresManagementScope } from '@/controllers/managementScope'
beforeEach(()=>acceptManagementScope(null))
it('scopes platform business reads and writes with exceptions for independent calls',()=>{
  expect(requiresManagementScope('get','/api/v1/apps/a')).toBe(true)
  expect(requiresManagementScope('post','/api/v2/assistant/invoke')).toBe(false)
  expect(requiresManagementScope('post','/api/v1/apps/a/versions/v/preview?purpose=approval')).toBe(false)
  expect(requiresManagementScope('post','/api/v1/apps/a/actions/resume')).toBe(true)
  expect(requiresManagementScope('patch','/api/v1/apps/a/data/tables/t/rows/1')).toBe(true)
})
it('applies the browser tenant to temporary and knowledge-scoped uploads',()=>{
  expect(requiresManagementScope('post','/api/v1/knowledge/upload')).toBe(true)
  expect(requiresManagementScope('post','/api/v1/knowledge/upload/')).toBe(true)
  expect(requiresManagementScope('post','/api/v1/knowledge/upload/3')).toBe(true)
})
it('uses the browser tenant when reading or saving an asset classification',()=>{
  const path='/api/v1/company-boards/asset-context/app%3A1'
  expect(requiresManagementScope('get',path)).toBe(true)
  expect(requiresManagementScope('put',path)).toBe(true)
})
it('never derives an authorization scope from saved browser storage or global values',()=>{
  vi.stubGlobal('localStorage',{getItem:vi.fn(()=> '999'),setItem:vi.fn()})
  expect(managementRequestScope()).toBeNull()
  acceptManagementScope('3')
  expect(managementRequestScope()).toBe(3)
  acceptManagementScope('global')
  expect(managementRequestScope()).toBe(3)
})

it('protects Dify management writes without applying the management tenant to launches', () => {
  expect(requiresManagementScope('post', '/api/v1/remote-dify-apps')).toBe(true)
  expect(requiresManagementScope('patch', '/api/v1/remote-dify-apps/a')).toBe(true)
  for (const action of ['publish', 'stop', 'resume', 'withdraw']) {
    expect(requiresManagementScope('post', `/api/v1/remote-dify-apps/a/${action}`)).toBe(true)
  }
  expect(requiresManagementScope('get', '/api/v1/remote-dify-apps/a')).toBe(false)
  expect(requiresManagementScope('post', '/api/v1/workbench/remote-dify/a/launch')).toBe(false)
})
