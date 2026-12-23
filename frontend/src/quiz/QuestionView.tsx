import { useCallback, useId, useRef, useState, type MouseEvent } from 'react'

import { plainText, resolveImageSrc, splitBlanks } from './html'
import RichHtml from './RichHtml'
import {
  addHotspotPoint,
  blankValue,
  blanksOf,
  categoryOf,
  choicesOf,
  clamp01,
  defaultValue,
  hasFormatting,
  hotspotPoints,
  htmlToText,
  moveOrdering,
  setBlank,
  setCategory,
  setMatch,
  slugOf,
  textToHtml,
  toggleMulti,
} from './response'
import { SLUG, type Blank, type ResponseValue, type SessionItem } from './types'

type Props = {
  sessionItem: SessionItem
  /** いまの回答。まだ答えていなければ undefined */
  value: ResponseValue | undefined
  onChange: (value: ResponseValue) => void
  /** 画像・相対URLの基準（例 https://nu.instructure.com） */
  canvasBase: string
  readOnly?: boolean
  /** アプリで答えられない形式（ファイル提出など）で、Canvas で開くための動作 */
  onOpenInCanvas?: () => void
}

function ChoiceBody({ html, canvasBase }: { html: string; canvasBase: string }) {
  return <RichHtml html={html} canvasBase={canvasBase} className="quiz-choice-body" />
}

export default function QuestionView({ sessionItem, value, onChange, canvasBase, readOnly = false, onOpenInCanvas }: Props) {
  const item = sessionItem.item
  const slug = slugOf(item)
  const data = item.interaction_data ?? {}
  const groupName = useId()
  const current = value === undefined ? defaultValue(item) : value
  // 説明文だけの欄は問題ではないので、番号を付けない
  const heading = slug === SLUG.noInteraction ? '説明' : `問${sessionItem.question_number}`

  const renderBlankControl = useCallback(
    (blank: Blank | undefined) => {
      if (!blank) return <span className="quiz-img-missing">［空欄を表示できません］</span>
      const label = `空欄${blanksOf(data).findIndex((b) => b.id === blank.id) + 1}`
      const v = blankValue(current, blank.id)
      if (blank.answer_type === 'openEntry') {
        return (
          <input
            className="quiz-blank"
            type="text"
            aria-label={label}
            value={v}
            disabled={readOnly}
            autoComplete="off"
            autoCapitalize="none"
            onChange={(e) => onChange(setBlank(current, blank.id, e.target.value))}
          />
        )
      }
      // dropdown / wordbank
      const choices = blank.choices ?? data.word_bank_choices ?? []
      return (
        <select className="quiz-blank" aria-label={label} value={v} disabled={readOnly} onChange={(e) => onChange(setBlank(current, blank.id, e.target.value))}>
          <option value="">選択してください</option>
          {choices.map((c) => (
            <option key={c.id} value={c.id}>
              {plainText(c.item_body)}
            </option>
          ))}
        </select>
      )
    },
    [current, data, onChange, readOnly],
  )

  const stem = (renderBlank?: (id: string) => React.ReactNode) => (
    <RichHtml html={item.item_body ?? ''} canvasBase={canvasBase} renderBlank={renderBlank} className="quiz-stem" />
  )

  let body: React.ReactNode
  switch (slug) {
    case SLUG.choice: {
      body = (
        <>
          {stem()}
          <fieldset className="quiz-options" disabled={readOnly}>
            <legend className="sr-only">{heading}の選択肢</legend>
            {choicesOf(data).map((c) => (
              <label key={c.id} className={`quiz-choice${current === c.id ? ' on' : ''}`}>
                <input type="radio" name={groupName} checked={current === c.id} onChange={() => onChange(c.id)} />
                <ChoiceBody html={c.item_body} canvasBase={canvasBase} />
              </label>
            ))}
          </fieldset>
        </>
      )
      break
    }
    case SLUG.multiAnswer: {
      const picked = Array.isArray(current) ? (current as string[]) : []
      body = (
        <>
          {stem()}
          <p className="muted quiz-hint">当てはまるものをすべて選んでください</p>
          <fieldset className="quiz-options" disabled={readOnly}>
            <legend className="sr-only">{heading}の選択肢</legend>
            {choicesOf(data).map((c) => (
              <label key={c.id} className={`quiz-choice${picked.includes(c.id) ? ' on' : ''}`}>
                <input type="checkbox" checked={picked.includes(c.id)} onChange={() => onChange(toggleMulti(current, c.id))} />
                <ChoiceBody html={c.item_body} canvasBase={canvasBase} />
              </label>
            ))}
          </fieldset>
        </>
      )
      break
    }
    case SLUG.trueFalse: {
      const labels: [boolean, string][] = [
        [true, data.true_choice || '正しい'],
        [false, data.false_choice || '誤り'],
      ]
      body = (
        <>
          {stem()}
          <fieldset className="quiz-options" disabled={readOnly}>
            <legend className="sr-only">{heading}の選択肢</legend>
            {labels.map(([v, text]) => (
              <label key={String(v)} className={`quiz-choice${current === v ? ' on' : ''}`}>
                <input type="radio" name={groupName} checked={current === v} onChange={() => onChange(v)} />
                <span>{text}</span>
              </label>
            ))}
          </fieldset>
        </>
      )
      break
    }
    case SLUG.ordering: {
      const choices = new Map(choicesOf(data).map((c) => [c.id, c]))
      const ids = (Array.isArray(current) ? (current as string[]) : choicesOf(data).map((c) => c.id)).filter((id) => choices.has(id))
      body = (
        <>
          {stem()}
          <p className="muted quiz-hint">上下のボタンで正しい順に並べ替えてください</p>
          <ol className="quiz-ordering">
            {ids.map((id, i) => (
              <li key={id}>
                <span className="quiz-order-no">{i + 1}</span>
                <ChoiceBody html={choices.get(id)!.item_body} canvasBase={canvasBase} />
                <span className="quiz-order-btns">
                  <button type="button" aria-label={`${i + 1}番目を上へ`} disabled={readOnly || i === 0} onClick={() => onChange(moveOrdering(ids, i, -1))}>
                    ↑
                  </button>
                  <button type="button" aria-label={`${i + 1}番目を下へ`} disabled={readOnly || i === ids.length - 1} onClick={() => onChange(moveOrdering(ids, i, 1))}>
                    ↓
                  </button>
                </span>
              </li>
            ))}
          </ol>
          {value === undefined && (
            // 最初の並びが正しいこともある。動かさなくても答えられるようにする
            <button type="button" disabled={readOnly} onClick={() => onChange(ids)}>
              この並びで回答する
            </button>
          )}
        </>
      )
      break
    }
    case SLUG.matching: {
      body = (
        <>
          {stem()}
          <div className="quiz-matching">
            {(data.questions ?? []).map((q, i) => {
              const v = current && typeof current === 'object' && !Array.isArray(current) ? ((current as Record<string, string>)[q.id] ?? '') : ''
              return (
                <div className="quiz-match-row" key={q.id}>
                  <div className="quiz-match-q">
                    <RichHtml html={q.item_body} canvasBase={canvasBase} />
                  </div>
                  <select aria-label={`組み合わせ${i + 1}`} value={v} disabled={readOnly} onChange={(e) => onChange(setMatch(current, q.id, e.target.value))}>
                    <option value="">選択してください</option>
                    {(data.answers ?? []).map((a) => (
                      <option key={a} value={a}>
                        {plainText(a)}
                      </option>
                    ))}
                  </select>
                </div>
              )
            })}
          </div>
        </>
      )
      break
    }
    case SLUG.categorization: {
      const order = data.category_order ?? Object.keys(data.categories ?? {})
      body = (
        <>
          {stem()}
          <p className="muted quiz-hint">それぞれの項目を、当てはまるカテゴリに分けてください</p>
          <div className="quiz-matching">
            {Object.values(data.distractors ?? {}).map((d) => (
              <div className="quiz-match-row" key={d.id}>
                <div className="quiz-match-q">
                  <RichHtml html={d.item_body} canvasBase={canvasBase} />
                </div>
                <select
                  aria-label={`カテゴリ：${plainText(d.item_body).slice(0, 20)}`}
                  value={categoryOf(current, d.id)}
                  disabled={readOnly}
                  onChange={(e) => onChange(setCategory(current, order, d.id, e.target.value || null))}
                >
                  <option value="">未分類</option>
                  {order.map((cid) => (
                    <option key={cid} value={cid}>
                      {plainText(data.categories?.[cid]?.item_body ?? '')}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>
        </>
      )
      break
    }
    case SLUG.fillBlank:
    case SLUG.richFillBlank: {
      const blanks = blanksOf(data)
      const byId = new Map(blanks.map((b) => [b.id, b]))
      const hasMarkers = splitBlanks(item.item_body ?? '').some((s) => s.kind === 'blank')
      body = hasMarkers ? (
        stem((id) => renderBlankControl(byId.get(id)))
      ) : (
        // 空欄の印が問題文にない形式（古い穴埋め）は、問題文の下にまとめて出す
        <>
          {stem()}
          <div className="quiz-matching">
            {blanks.map((b) => (
              <div className="quiz-match-row" key={b.id}>
                {renderBlankControl(b)}
              </div>
            ))}
          </div>
        </>
      )
      break
    }
    case SLUG.numeric:
    case SLUG.formula: {
      body = (
        <>
          {stem()}
          <input
            className="quiz-number"
            type="text"
            inputMode="decimal"
            aria-label={`${heading}の答え`}
            value={typeof current === 'string' ? current : ''}
            disabled={readOnly}
            autoComplete="off"
            onChange={(e) => onChange(e.target.value)}
          />
        </>
      )
      break
    }
    case SLUG.essay: {
      body = (
        <>
          {stem()}
          <EssayInput label={`${heading}の答え`} html={typeof current === 'string' ? current : ''} readOnly={readOnly} onChange={onChange} />
        </>
      )
      break
    }
    case SLUG.hotSpot:
      body = (
        <HotSpot
          stem={stem()}
          imageUrl={data.image_url}
          canvasBase={canvasBase}
          value={current}
          hotspotsCount={data.hotspots_count}
          readOnly={readOnly}
          onChange={onChange}
        />
      )
      break
    case SLUG.fileUpload:
      body = (
        <>
          {stem()}
          <p className="notice">ファイルの提出は、このアプリではまだできません。Canvasの画面で提出してください。</p>
          {onOpenInCanvas && (
            <button type="button" onClick={onOpenInCanvas}>
              Canvasで開く
            </button>
          )}
        </>
      )
      break
    case SLUG.noInteraction:
      body = stem()
      break
    default:
      body = (
        <>
          {stem()}
          <p className="notice">この形式（{item.interaction_type?.name || slug || '不明'}）は、アプリではまだ答えられません。Canvasの画面で答えてください。</p>
          {onOpenInCanvas && (
            <button type="button" onClick={onOpenInCanvas}>
              Canvasで開く
            </button>
          )}
        </>
      )
  }

  return (
    <section className="quiz-q" aria-label={heading}>
      <header className="quiz-q-head">
        <h2>{heading}</h2>
        {typeof sessionItem.points_possible === 'number' && <span className="muted">{sessionItem.points_possible}点</span>}
        {sessionItem.required && <span className="badge warn">必須</span>}
      </header>
      {sessionItem.stimulus?.body && (
        <div className="quiz-stimulus">
          {sessionItem.stimulus.title && <strong>{sessionItem.stimulus.title}</strong>}
          <RichHtml html={sessionItem.stimulus.body} canvasBase={canvasBase} />
        </div>
      )}
      {body}
    </section>
  )
}

// 記述・短答の入力欄。回答は HTML で持ち（SDK のエディタの出力に合わせる）、欄には文字に戻して出す。
// 打っている間は文字をそのまま持つ（HTML から戻すと末尾の空白などが変わるため）。
// 一括入力などで回答が外から変わった時は、欄の文字もそれに合わせる（画面と提出内容を食い違わせない）
function EssayInput({ label, html, readOnly, onChange }: { label: string; html: string; readOnly: boolean; onChange: (v: ResponseValue) => void }) {
  const [text, setText] = useState(() => htmlToText(html))
  const [seen, setSeen] = useState(html)
  if (html !== seen) {
    setSeen(html)
    setText(htmlToText(html))
  }
  return (
    <>
      <textarea
        className="quiz-essay"
        rows={6}
        aria-label={label}
        value={text}
        disabled={readOnly}
        onChange={(e) => {
          const next = textToHtml(e.target.value)
          setText(e.target.value)
          setSeen(next)
          onChange(next)
        }}
      />
      {hasFormatting(html) && <p className="muted quiz-hint">Canvasで付けた太字・画像などは、ここには出ません。書き直すと消えます。</p>}
    </>
  )
}

type HotSpotProps = {
  stem: React.ReactNode
  imageUrl: string | undefined
  canvasBase: string
  value: ResponseValue
  hotspotsCount: number | undefined
  readOnly: boolean
  onChange: (v: ResponseValue) => void
}

// ホットスポット：画像をタップした位置を、画像の幅・高さに対する割合（0〜1）で記録する
function HotSpot({ stem, imageUrl, canvasBase, value, hotspotsCount, readOnly, onChange }: HotSpotProps) {
  const imgRef = useRef<HTMLImageElement | null>(null)
  const src = imageUrl ? resolveImageSrc(imageUrl, canvasBase) : null
  const points = hotspotPoints(value)

  function onClick(e: MouseEvent<HTMLImageElement>) {
    if (readOnly || !imgRef.current) return
    const r = imgRef.current.getBoundingClientRect()
    if (r.width === 0 || r.height === 0) return
    onChange(addHotspotPoint(value, { x: clamp01((e.clientX - r.left) / r.width), y: clamp01((e.clientY - r.top) / r.height) }, hotspotsCount))
  }

  return (
    <>
      {stem}
      {src ? (
        <div className="quiz-hotspot">
          <img ref={imgRef} src={src} alt="回答用の画像（タップして位置を選ぶ）" referrerPolicy="no-referrer" onClick={onClick} draggable={false} />
          {points.map((p, i) => (
            <span key={i} className="quiz-hotspot-dot" style={{ left: `${p.x * 100}%`, top: `${p.y * 100}%` }} aria-hidden="true" />
          ))}
        </div>
      ) : (
        <p className="notice">回答用の画像を表示できません。Canvasの画面で答えてください。</p>
      )}
      <div className="btn-row">
        <button type="button" disabled={readOnly || points.length === 0} onClick={() => onChange({} as ResponseValue)}>
          選択をやり直す
        </button>
        <span className="muted">{points.length > 0 ? `${points.length}か所を選択中` : '画像をタップして位置を選んでください'}</span>
      </div>
    </>
  )
}
