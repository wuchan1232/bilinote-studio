export interface RecordSnapshot {
  fields: Record<string, unknown>
  version?: number
  legacy?: string
  exists: boolean
}

interface StoredEntry {
  fields: Record<string, unknown>
  version?: number
  deleted?: boolean
}

const memoryDb = new Map<string, StoredEntry>()

export const recordStorageDriver = {
  async read(name: string): Promise<RecordSnapshot> {
    await Promise.resolve()
    const entry = memoryDb.get(name)
    if (!entry) return { fields: {}, exists: false }
    return {
      fields: { ...entry.fields },
      version: entry.version,
      exists: !entry.deleted,
    }
  },
  async commit(
    name: string,
    fields: string[] | null,
    changes: [string, unknown][],
    removed: string[],
    version?: number,
    deleted = false,
  ): Promise<void> {
    await Promise.resolve()
    const prev = memoryDb.get(name)
    const nextFields: Record<string, unknown> = { ...(prev?.fields || {}) }
    for (const [k, v] of changes) nextFields[k] = v
    for (const k of removed) delete nextFields[k]
    memoryDb.set(name, {
      fields: fields ? Object.fromEntries(fields.filter(f => f in nextFields).map(f => [f, nextFields[f]])) : nextFields,
      version,
      deleted,
    })
  },
}
