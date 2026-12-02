import { create } from 'zustand'

interface PlaybackClockState {
  seconds: number | null
  setSeconds: (value: number | null) => void
}

export const usePlaybackClockStore = create<PlaybackClockState>(set => ({
  seconds: null,
  setSeconds: value => set(state => (state.seconds === value ? state : { seconds: value })),
}))
