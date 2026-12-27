import { create } from 'zustand'

/** 本次启动是否已读过笔记库。单独存放：taskStore 会整份写入本机存储。 */
export const useNotesReadyStore = create<{ ready: boolean }>(() => ({ ready: false }))
