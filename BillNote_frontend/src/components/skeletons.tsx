import { Skeleton, SkeletonArea, SkeletonText } from '@/components/ui/skeleton'
import { savedReaderSettings } from '@/utils/readerSettings'

/** 各处占位沿用正式内容的类名和层级，换成正式内容时不移动。 */

const titleWidths = ['78%', '62%', '86%', '70%', '56%', '74%', '66%', '82%']

export function NoteListSkeleton() {
  return <SkeletonArea label="正在读取笔记" className="flex flex-col gap-0.5">
    {titleWidths.map(width => (
      <div key={width} className="py-2 pl-[34px] pr-2">
        <div className="text-xs font-medium"><SkeletonText width={width} /></div>
        <div className="mt-0.5 text-[11px]"><SkeletonText width={88} /></div>
      </div>
    ))}
  </SkeletonArea>
}

function BodyLines({ widths }: { widths: string[] }) {
  return <>{widths.map((width, index) => <SkeletonText key={index} width={width} />)}</>
}

export function ReaderBodySkeleton() {
  return <SkeletonArea label="正在读取正文" className="reader-skeleton">
    {[0, 1, 2].map(section => (
      <section key={section} className="reader-skeleton-section">
        <div className="reader-skeleton-heading"><SkeletonText width={['46%', '38%', '52%'][section]} /></div>
        <div className="reader-skeleton-text"><BodyLines widths={['100%', '96%', '64%']} /></div>
        <div className="reader-skeleton-text"><BodyLines widths={['98%', '72%']} /></div>
        {section === 0 && <Skeleton className="reader-skeleton-block" />}
      </section>
    ))}
  </SkeletonArea>
}

export function ReaderSkeleton({ source = true }: { source?: boolean }) {
  const { fontSize, wide } = savedReaderSettings()
  return <div className="reader-skeleton-frame"><div className={`mx-auto w-full px-4 pt-6 ${wide ? '' : 'max-w-[860px]'}`} style={{ fontSize }}>
    {source && <SkeletonArea label="正在读取笔记" className="video-source-row reader-skeleton-source">
      <Skeleton className="h-[63px] w-[112px]" />
      <span className="video-source-text w-full"><SkeletonText width="42%" /><SkeletonText width="58%" /></span>
    </SkeletonArea>}
    <ReaderBodySkeleton />
  </div></div>
}

export function ReviewListSkeleton() {
  return <SkeletonArea label="正在汇总复习条目" className="flex flex-col gap-2.5 pb-1">
    {titleWidths.slice(0, 5).map(width => (
      <div key={width} className="rounded-xl border border-[var(--surface-hairline)] p-3">
        <div className="flex h-7 items-center justify-between gap-2 text-[11px]">
          <SkeletonText width="46%" />
          <Skeleton className="h-6 w-14 rounded-full" />
        </div>
        <p className="mt-2 text-[13px] leading-relaxed"><SkeletonText width={width} /></p>
      </div>
    ))}
  </SkeletonArea>
}

export function ChatSkeleton() {
  return <SkeletonArea label="正在读取对话" className="flex flex-col gap-7">
    <Skeleton className="h-12 w-2/5 self-end rounded-2xl" />
    <div className="flex flex-col leading-[1.8]"><BodyLines widths={['94%', '100%', '88%', '46%']} /></div>
    <Skeleton className="h-12 w-1/3 self-end rounded-2xl" />
    <div className="flex flex-col leading-[1.8]"><BodyLines widths={['98%', '70%']} /></div>
  </SkeletonArea>
}

export function SettingsRowsSkeleton({ rows, detail = true, label = '正在读取设置' }: { rows: number; detail?: boolean; label?: string }) {
  return <SkeletonArea label={label}>
    {Array.from({ length: rows }, (_, index) => (
      <div key={index} className="settings-row">
        <div>
          <h2><SkeletonText width={[84, 108, 72, 96][index % 4]} /></h2>
          {detail && <p><SkeletonText width={['52%', '64%', '44%'][index % 3]} /></p>}
        </div>
        <Skeleton className="h-5 w-14 rounded-full" />
      </div>
    ))}
  </SkeletonArea>
}

export function PanelSkeleton({ label }: { label: string }) {
  return <SkeletonArea label={label} className="flex h-full flex-col gap-4 p-4">
    <SkeletonText width="38%" />
    <div className="flex flex-col leading-[1.8]"><BodyLines widths={['100%', '92%', '64%']} /></div>
    <div className="flex flex-col leading-[1.8]"><BodyLines widths={['96%', '54%']} /></div>
  </SkeletonArea>
}
