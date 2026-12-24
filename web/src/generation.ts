import type { GenerationStatus } from './types'

export function generationLabel(generation: GenerationStatus): string {
  let label =
    generation.status === 'completed'
      ? '后台生成已完成'
      : generation.status === 'paused'
        ? '后台生成已暂停'
        : '后台生成中'
  if (generation.total > 0) {
    label += `（已生成 ${generation.generated}/${generation.total}`
    if (generation.failed > 0) {
      label += `，${generation.failed} 句失败`
    }
    label += '）'
  }
  return label
}

export function generationAction(
  generation: GenerationStatus,
): 'pause' | 'resume' | null {
  if (generation.status === 'completed') {
    return null
  }
  return generation.paused || generation.status === 'paused' ? 'resume' : 'pause'
}

export function generationButtonLabel(
  action: 'pause' | 'resume',
): string {
  return action === 'pause' ? '暂停生成' : '恢复生成'
}
