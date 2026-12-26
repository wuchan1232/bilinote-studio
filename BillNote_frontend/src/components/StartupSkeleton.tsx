import studioMark from '@/assets/studio-mark.svg?raw'
import { NoteListSkeleton, ReaderSkeleton } from '@/components/skeletons'
import { Skeleton } from '@/components/ui/skeleton'
import './startup.css'

export const studioMarkMarkup = studioMark.replaceAll('#fff', 'currentColor')

function sidebarOpen() {
  try { return localStorage.getItem('bilinote-reading-sidebar-v1') !== 'closed' } catch { return true }
}

/** 尺寸与工作台一致（侧栏 46、笔记库 268、顶栏 44），接上正式界面时不跳动。 */
export default function StartupSkeleton({ label }: { label: string }) {
  return (
    <main className="startup-skeleton-shell" aria-busy="true" aria-label={label}>
      <aside className="startup-skeleton-rail" aria-hidden="true">
        <span className="studio-brand-mark" dangerouslySetInnerHTML={{ __html: studioMarkMarkup }} />
        <Skeleton className="h-6 w-6" />
        <Skeleton className="h-6 w-6" />
      </aside>
      {sidebarOpen() && <aside className="startup-skeleton-sidebar" aria-hidden="true">
        <Skeleton className="mb-6 h-8 w-full" />
        <NoteListSkeleton />
      </aside>}
      <section className="startup-skeleton-main">
        <div className="startup-skeleton-body" aria-hidden="true"><ReaderSkeleton /></div>
        <div className="startup-skeleton-pill" role="status">
          <span className="startup-pulse" aria-hidden="true" />
          <span>{label}…</span>
        </div>
      </section>
    </main>
  )
}
