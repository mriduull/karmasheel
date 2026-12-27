import { describe, expect, it } from 'vitest'
import { buildJobBrowseSearchParams, type JobBrowseFilters } from './jobs'

describe('buildJobBrowseSearchParams', () => {
  it('builds an empty query string with no filters', () => {
    expect(buildJobBrowseSearchParams({}).toString()).toBe('')
  })

  it('maps category/subcategory/workType to the backend query param names', () => {
    const params = buildJobBrowseSearchParams({ category: 1, subcategory: 2, workType: 'CONTRACT' })

    expect(params.get('category')).toBe('1')
    expect(params.get('subcategory')).toBe('2')
    expect(params.get('work_type')).toBe('CONTRACT')
  })

  it('has no way to put a place or a distance in the URL', () => {
    const params = buildJobBrowseSearchParams({ latitude: 27.7, longitude: 85.3, maxDistanceKm: 20 } as JobBrowseFilters)

    expect(params.toString()).toBe('')
  })
})
