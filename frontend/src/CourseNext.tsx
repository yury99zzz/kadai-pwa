import LatestFile from './LatestFile'
import { plainName } from './lead'
import { useLatest } from './useAhead'

/** 課題の詳細の下に出す、その科目の最新の資料。なければ何も出さない */
export default function CourseNext({ courseId, name }: { courseId: number; name: string }) {
  const file = useLatest()?.find((x) => x.course_id === courseId)
  if (!file) return null
  return (
    <section className="course-next">
      <h2 className="section">{plainName(name)}</h2>
      <LatestFile file={file} className="rel-row">
        <span>
          最新の資料：<span data-title>{file.name}</span>
        </span>
      </LatestFile>
    </section>
  )
}
