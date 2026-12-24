import { Link } from 'react-router-dom'

import Icon from './Icon'
import { plainName } from './lead'
import { useLatest } from './useAhead'

/** 課題の詳細の下に出す、その科目の最新の資料。なければ何も出さない */
export default function CourseNext({ courseId, name }: { courseId: number; name: string }) {
  const file = useLatest()?.find((x) => x.course_id === courseId)
  if (!file) return null
  return (
    <section className="course-next">
      <h2 className="section">{plainName(name)}</h2>
      <Link className="rel-row" to={`/materials/view/${file.id}?k=backup&n=${encodeURIComponent(file.name)}`}>
        <span>
          最新の資料：<span data-title>{file.name}</span>
        </span>
        <Icon name="chevronRight" className="chev" />
      </Link>
    </section>
  )
}
