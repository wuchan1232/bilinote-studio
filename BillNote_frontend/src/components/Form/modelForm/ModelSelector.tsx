import { useState, useEffect, useMemo } from 'react'
import { useModelStore } from '@/store/modelStore'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Button } from '@/components/ui/button'
import toast from 'react-hot-toast'
import { isTranscriptionModel } from '@/utils/modelCapabilities'
import { modelDisplayName } from '@/utils/modelDisplay'

interface ModelSelectorProps {
  providerId: string
}

export function ModelSelector({ providerId }: ModelSelectorProps) {
  const models = useModelStore(state => state.models)
  const loading = useModelStore(state => state.loading)
  const selectedModel = useModelStore(state => state.selectedModel)
  const loadModels = useModelStore(state => state.loadModels)
  const setSelectedModel = useModelStore(state => state.setSelectedModel)
  const addNewModel = useModelStore(state => state.addNewModel)
  const [search, setSearch] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const filteredModels = useMemo(() => {
    const keywords = search.trim().toLowerCase().split(/\s+/).filter(Boolean)
    return models.filter(model => {
      if (isTranscriptionModel(model.id)) return false
      if (!keywords.length) return true
      const target = model.id.toLowerCase()
      return keywords.every(kw => target.includes(kw))
    })
  }, [models, search])

  useEffect(() => {
    if (providerId) {
      loadModels(providerId)
    }
  }, [providerId, loadModels])

  const handleSubmit = async () => {
    if (!selectedModel) {
      toast.error('请选择一个模型')
      return
    }
    if (isTranscriptionModel(selectedModel)) { toast.error('语音模型请在 设置 → 语音 中管理'); return }
    try {
      setSubmitting(true)
      await addNewModel(providerId, selectedModel, displayName)
      toast.success('保存模型成功 🎉')
    } catch {
      toast.error('保存失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-2 font-bold">
        <span>选择模型</span>
        <Button
          variant="ghost"
          type="button"
          onClick={() => loadModels(providerId)}
          disabled={loading}
        >
          {loading ? '加载中...' : '刷新模型'}
        </Button>
      </div>

      <Select value={selectedModel} onValueChange={setSelectedModel}>
        <SelectTrigger className="w-[300px]">
          <SelectValue placeholder="请选择模型" />
        </SelectTrigger>
        <SelectContent>
          <div className="p-2">
            <Input
              placeholder="搜索模型..."
              value={search}
              onChange={e => setSearch(e.target.value)}
              className="h-8"
            />
          </div>
          {filteredModels.map((model, index) => (
            <SelectItem key={`${model.id}-${index}`} value={model.id}>
              {modelDisplayName({ model_name: model.id })}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      <Input aria-label="模型展示名" placeholder="展示名（可选；留空使用 API 名称）" value={displayName} onChange={event => setDisplayName(event.target.value)} />

      <Button onClick={handleSubmit} disabled={submitting || !selectedModel}>
        {submitting ? '保存中...' : '保存模型'}
      </Button>
    </div>
  )
}
