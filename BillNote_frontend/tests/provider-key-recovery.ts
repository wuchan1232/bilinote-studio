import assert from 'node:assert/strict'
import {
  applyProviderFieldDraft,
  assertMatchingProviderRecord,
  buildProviderEditPatch,
  buildProviderUpdatePayload,
  isProviderOnlineActionsBlocked,
  mergeProvidersPreservingRecovery,
  normalizeRawProvider,
  resolveEffectiveProviderProtocol,
  resolveProviderDecryptionFailedOnLoad,
  resolveProviderRecoveryAfterSave,
  saveProviderWithReadbackVerification,
  shouldSubmitProviderApiKey,
  updateProviderFieldDraft,
} from '../src/utils/providerRecovery.ts'

// 1. Safe response normalization preserves api_key_decryption_failed and api_key_configured.
const broken = normalizeRawProvider({
  id: 'cross-machine',
  name: 'CrossMachine',
  logo: 'custom',
  api_key: '',
  api_key_configured: false,
  api_key_decryption_failed: true,
  base_url: 'https://api.example.invalid/v1',
  type: 'custom',
  enabled: 1,
  protocol: 'openai-chat',
})
assert.equal(broken.apiKeyDecryptionFailed, true)
assert.equal(broken.apiKeyConfigured, false)
assert.equal(isProviderOnlineActionsBlocked(broken), true)

// Local keyless provider is NOT blocked when decryption did not fail.
const ollama = normalizeRawProvider({
  id: 'ollama',
  name: 'Ollama',
  logo: 'ollama',
  api_key: '',
  api_key_configured: false,
  api_key_decryption_failed: false,
  base_url: 'http://127.0.0.1:11434/v1',
  type: 'built-in',
  enabled: 1,
  protocol: 'openai-chat',
})
assert.equal(ollama.apiKeyDecryptionFailed, false)
assert.equal(isProviderOnlineActionsBlocked(ollama), false)

// 2. Toggle switch sends ONLY id + enabled, never api_key.
const togglePayload = buildProviderUpdatePayload({ id: 'cross-machine', enabled: 0 })
assert.deepEqual(togglePayload, { id: 'cross-machine', enabled: 0 })
assert.equal('api_key' in togglePayload, false)

// 3. Blank, whitespace, masked, or untouched apiKey MUST omit api_key from update payload.
assert.equal(shouldSubmitProviderApiKey('', true), false)
assert.equal(shouldSubmitProviderApiKey('   ', true), false)
assert.equal(shouldSubmitProviderApiKey('sk-1****abcd', true), false)
assert.equal(shouldSubmitProviderApiKey('sk-real-key', false), false)
assert.equal(shouldSubmitProviderApiKey(' sk-real-key ', true), true)

const metadataOnly = buildProviderUpdatePayload({
  id: 'cross-machine',
  name: 'Renamed',
  baseUrl: 'https://api.example.invalid/v1',
  protocol: 'anthropic',
  apiKey: '',
  apiKeyTouched: true,
})
assert.equal('api_key' in metadataOnly, false)
assert.equal(metadataOnly.name, 'Renamed')
assert.equal(metadataOnly.protocol, 'anthropic')

const maskedSave = buildProviderUpdatePayload({
  id: 'p1',
  name: 'Healthy',
  apiKey: 'sk-a****9999',
  apiKeyTouched: true,
})
assert.equal('api_key' in maskedSave, false)

const reenteredSave = buildProviderUpdatePayload({
  id: 'cross-machine',
  name: 'CrossMachine',
  apiKey: '  sk-fresh-secret-2026  ',
  apiKeyTouched: true,
})
assert.equal(reenteredSave.api_key, 'sk-fresh-secret-2026')

// 4. Edit patch submits ONLY changed fields relative to baseline snapshot.
const baseline = {
  name: 'CrossMachine',
  apiKey: '',
  baseUrl: 'https://api.example.invalid/v1',
  type: 'custom',
  protocol: 'openai-chat' as const,
}
const keyOnlyEdit = buildProviderEditPatch(
  'cross-machine',
  { ...baseline, apiKey: '  sk-fresh-secret-2026  ' },
  baseline,
)
assert.equal(keyOnlyEdit.hasChanges, true)
assert.equal(keyOnlyEdit.attemptedKeyUpdate, true)
assert.deepEqual(keyOnlyEdit.payload, {
  id: 'cross-machine',
  api_key: 'sk-fresh-secret-2026',
})

const nameOnlyEdit = buildProviderEditPatch(
  'cross-machine',
  { ...baseline, name: 'CrossMachine Renamed' },
  baseline,
)
assert.equal(nameOnlyEdit.hasChanges, true)
assert.equal(nameOnlyEdit.attemptedKeyUpdate, false)
assert.deepEqual(nameOnlyEdit.payload, {
  id: 'cross-machine',
  name: 'CrossMachine Renamed',
})

const noopEdit = buildProviderEditPatch('cross-machine', { ...baseline }, baseline)
assert.equal(noopEdit.hasChanges, false)
assert.equal(noopEdit.attemptedKeyUpdate, false)

// 5. Normalization preserves missing/null api_key_decryption_failed as undefined so recovery never clears prematurely.
const missingFlag = normalizeRawProvider({
  id: 'cross-machine',
  name: 'CrossMachine',
  logo: 'custom',
  api_key: 'sk-a****9999',
  base_url: 'https://api.example.invalid/v1',
  type: 'custom',
  enabled: 1,
  protocol: 'openai-chat',
})
assert.equal(missingFlag.apiKeyDecryptionFailed, undefined)
assert.equal(isProviderOnlineActionsBlocked(missingFlag), false)
assert.deepEqual(resolveProviderRecoveryAfterSave(true, missingFlag, 'cross-machine'), {
  apiKeyDecryptionFailed: true,
  verified: false,
})

const nullFlag = normalizeRawProvider({
  id: 'cross-machine',
  name: 'CrossMachine',
  logo: 'custom',
  api_key: '',
  api_key_decryption_failed: null as unknown as boolean,
  base_url: 'https://api.example.invalid/v1',
  type: 'custom',
  enabled: 1,
  protocol: 'openai-chat',
})
assert.equal(nullFlag.apiKeyDecryptionFailed, undefined)
assert.deepEqual(resolveProviderRecoveryAfterSave(true, nullFlag, 'cross-machine'), {
  apiKeyDecryptionFailed: true,
  verified: false,
})

// Mismatched readback ID MUST also fail verification.
assert.deepEqual(
  resolveProviderRecoveryAfterSave(true, { id: 'other-provider', apiKeyDecryptionFailed: false }, 'cross-machine'),
  { apiKeyDecryptionFailed: true, verified: false },
)

assert.deepEqual(resolveProviderRecoveryAfterSave(true, null, 'cross-machine'), {
  apiKeyDecryptionFailed: true,
  verified: false,
})
assert.deepEqual(resolveProviderRecoveryAfterSave(true, { id: 'cross-machine', apiKeyDecryptionFailed: true }, 'cross-machine'), {
  apiKeyDecryptionFailed: true,
  verified: true,
})
assert.deepEqual(resolveProviderRecoveryAfterSave(true, { id: 'cross-machine', apiKeyDecryptionFailed: false }, 'cross-machine'), {
  apiKeyDecryptionFailed: false,
  verified: true,
})

// 6. List refresh missing decryption flag MUST preserve known `true` recovery state and never clear badges early.
const refreshedMissingList = [
  normalizeRawProvider({
    id: 'cross-machine',
    name: 'CrossMachine',
    logo: 'custom',
    api_key: '',
    base_url: 'https://api.example.invalid/v1',
    type: 'custom',
    enabled: 1,
    protocol: 'openai-chat',
  }),
]
const mergedPreserved = mergeProvidersPreservingRecovery([broken, ollama], refreshedMissingList)
assert.equal(mergedPreserved[0].apiKeyDecryptionFailed, true)
assert.equal(isProviderOnlineActionsBlocked(mergedPreserved[0]), true)

// Explicit `false` from server list refresh IS allowed to clear the badge.
const refreshedExplicitFalse = [
  normalizeRawProvider({
    id: 'cross-machine',
    name: 'CrossMachine',
    logo: 'custom',
    api_key: 'sk-a****9999',
    api_key_configured: true,
    api_key_decryption_failed: false,
    base_url: 'https://api.example.invalid/v1',
    type: 'custom',
    enabled: 1,
    protocol: 'openai-chat',
  }),
]
const mergedCleared = mergeProvidersPreservingRecovery([broken, ollama], refreshedExplicitFalse)
assert.equal(mergedCleared[0].apiKeyDecryptionFailed, false)

// 7. Per-field draft reopen regression: editing only `name`, leaving, and reopening after another
//    window updates `baseUrl` MUST preserve the newer server `baseUrl` and submit ONLY `{ id, name }`.
const fieldDraftAfterRename = updateProviderFieldDraft(undefined, 'name', 'CrossMachine v2', baseline)
assert.deepEqual(fieldDraftAfterRename, { name: 'CrossMachine v2' })
const serverUpdatedElsewhere = {
  ...baseline,
  baseUrl: 'https://new-endpoint.example.invalid/v1',
  protocol: 'anthropic' as const,
}
const reopenedFormState = applyProviderFieldDraft(serverUpdatedElsewhere, fieldDraftAfterRename)
assert.equal(reopenedFormState.name, 'CrossMachine v2')
assert.equal(reopenedFormState.baseUrl, 'https://new-endpoint.example.invalid/v1')
assert.equal(reopenedFormState.protocol, 'anthropic')

const reopenedSave = buildProviderEditPatch('cross-machine', reopenedFormState, serverUpdatedElsewhere)
assert.deepEqual(reopenedSave.payload, {
  id: 'cross-machine',
  name: 'CrossMachine v2',
})
assert.equal('base_url' in reopenedSave.payload, false)
assert.equal('protocol' in reopenedSave.payload, false)
assert.equal('api_key' in reopenedSave.payload, false)

// Reverting the edited field back to baseline clears the field draft cleanly.
assert.equal(updateProviderFieldDraft(fieldDraftAfterRename ?? undefined, 'name', baseline.name, baseline), null)

// 8. Initial load rejects mismatched provider IDs; reopening inherits known list failure state when detail omits flag.
const wrongIdReadback = normalizeRawProvider({
  id: 'other-provider',
  name: 'Other',
  logo: 'custom',
  api_key: 'sk-b****1111',
  api_key_configured: true,
  api_key_decryption_failed: false,
  base_url: 'https://other.example.invalid/v1',
  type: 'custom',
  enabled: 1,
  protocol: 'anthropic',
})
assert.throws(() => assertMatchingProviderRecord('cross-machine', wrongIdReadback), /不匹配/)
assert.equal(assertMatchingProviderRecord('cross-machine', broken).id, 'cross-machine')
assert.equal(resolveProviderDecryptionFailedOnLoad(missingFlag, broken, 'cross-machine'), true)
assert.equal(
  resolveProviderDecryptionFailedOnLoad({ id: 'other-provider', apiKeyDecryptionFailed: false }, broken, 'cross-machine'),
  true,
)
assert.equal(
  resolveProviderDecryptionFailedOnLoad({ id: 'cross-machine', apiKeyDecryptionFailed: false }, broken, 'cross-machine'),
  false,
)
assert.equal(resolveProviderDecryptionFailedOnLoad(missingFlag, ollama, 'cross-machine'), false)

// 9. Actual production save orchestration (`saveProviderWithReadbackVerification`):
//    - Mismatched ID or missing decryption flag MUST NOT invoke commitVerified (no store/protocol write, no early clear).
//    - When verified readback omits protocol, effectiveProtocol MUST prefer submitted patch.protocol over stale fallback.
assert.equal(resolveEffectiveProviderProtocol(undefined, 'anthropic', 'openai-chat'), 'anthropic')
assert.equal(resolveEffectiveProviderProtocol('gemini', 'anthropic', 'openai-chat'), 'gemini')
assert.equal(resolveEffectiveProviderProtocol(undefined, undefined, 'openai-responses'), 'openai-responses')

const committed: Array<{ id: string; protocol: string }> = []
const wrongIdOutcome = await saveProviderWithReadbackVerification({
  id: 'cross-machine',
  patch: { id: 'cross-machine', protocol: 'anthropic', apiKey: 'sk-new-key', apiKeyTouched: true },
  previousFailed: true,
  updateProvider: async () => undefined,
  loadProvider: async () => wrongIdReadback,
  resolveFallbackProtocol: () => 'openai-chat',
  commitVerified: (item, effectiveProtocol) => committed.push({ id: item.id, protocol: effectiveProtocol }),
})
assert.equal(wrongIdOutcome.verified, false)
assert.equal(wrongIdOutcome.apiKeyDecryptionFailed, true)
assert.deepEqual(committed, [])

const missingFlagOutcome = await saveProviderWithReadbackVerification({
  id: 'cross-machine',
  patch: { id: 'cross-machine', protocol: 'anthropic' },
  previousFailed: true,
  updateProvider: async () => undefined,
  loadProvider: async () => missingFlag,
  resolveFallbackProtocol: () => 'openai-chat',
  commitVerified: (item, effectiveProtocol) => committed.push({ id: item.id, protocol: effectiveProtocol }),
})
assert.equal(missingFlagOutcome.verified, false)
assert.equal(missingFlagOutcome.apiKeyDecryptionFailed, true)
assert.deepEqual(committed, [])

const omittedProtoReadback = normalizeRawProvider({
  id: 'cross-machine',
  name: 'CrossMachine',
  logo: 'custom',
  api_key: 'sk-a****9999',
  api_key_configured: true,
  api_key_decryption_failed: false,
  base_url: 'https://relay.example.invalid/v1',
  type: 'custom',
  enabled: 1,
})
const omittedProtoOutcome = await saveProviderWithReadbackVerification({
  id: 'cross-machine',
  patch: { id: 'cross-machine', protocol: 'anthropic' },
  previousFailed: true,
  updateProvider: async () => undefined,
  loadProvider: async () => omittedProtoReadback,
  resolveFallbackProtocol: () => 'openai-chat',
  commitVerified: (item, effectiveProtocol) => committed.push({ id: item.id, protocol: effectiveProtocol }),
})
assert.equal(omittedProtoOutcome.verified, true)
assert.equal(omittedProtoOutcome.apiKeyDecryptionFailed, false)
assert.equal(omittedProtoOutcome.effectiveProtocol, 'anthropic')
assert.deepEqual(committed, [{ id: 'cross-machine', protocol: 'anthropic' }])

console.log('Provider key recovery checks passed.')
