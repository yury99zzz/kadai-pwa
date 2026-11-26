// New Quizzes の問題と回答の型。docs/reference/new-quizzes-api/taking-flow.md の §4・§5 が根拠。
// 問題は API が返したまま（snake_case）を持つ。回答を送る時のキーだけ、クライアントの実装どおりキャメルケース。

export type Choice = { id: string; item_body: string; position?: number }
export type Blank = { id: string; answer_type: string; choices?: Choice[] }

export type InteractionData = {
  // choice / multi-answer は配列、ordering はオブジェクト（id → {id, item_body}）のことがある
  choices?: Choice[] | Record<string, Choice>
  shuffled_order?: string[]
  // true-false
  true_choice?: string
  false_choice?: string
  // matching
  questions?: { id: string; item_body: string }[]
  answers?: string[]
  // categorization
  category_order?: string[]
  categories?: Record<string, { id: string; item_body: string }>
  distractors?: Record<string, { id: string; item_body: string }>
  // fill-blank / rich-fill-blank
  blanks?: Blank[]
  word_bank_choices?: Choice[]
  // hot-spot
  image_url?: string
  hotspots_count?: number
  // file-upload
  restrict_count?: boolean
  files_count?: string
  [key: string]: unknown
}

export type QuizItem = {
  id: string
  title?: string | null
  item_body: string
  interaction_type: { id?: string; slug: string; name?: string }
  interaction_data: InteractionData
  properties?: Record<string, unknown>
  user_response_type?: string
}

export type Stimulus = { title?: string; body?: string; instructions?: string; passage?: boolean; orientation?: string }

export type SessionItem = {
  position: number
  question_number: number
  points_possible?: number
  required?: boolean | null
  calculator_type?: string
  stimulus?: Stimulus | null
  stimulus_key?: string | null
  quiz_entry_id?: string
  bola_position?: number | null
  item: QuizItem
}

export type Point = { x: number; y: number }
export type BlankValue = { id: string; value: string | null; type?: string }
export type CategoryValue = { id: string; value: string[]; type: 'ArrayText' }
export type UploadedFile = { id: number; name: string; url: string; size: number }

export type ResponseValue =
  | null
  | string
  | boolean
  | string[]
  | Record<string, string>
  | BlankValue[]
  | CategoryValue[]
  | Point
  | Point[]
  | UploadedFile[]

export type UserResponse = { value: ResponseValue; properties: Record<string, unknown> }

// 提出（submit）の本文に入れる1問ぶん。キャメルケースはクライアントの実装に合わせている
export type ResponseEntry = {
  position: number
  itemId: string
  userResponse: UserResponse
  clientTimestamp: number
  invalid: boolean
}

export const SLUG = {
  choice: 'choice',
  multiAnswer: 'multi-answer',
  trueFalse: 'true-false',
  ordering: 'ordering',
  matching: 'matching',
  categorization: 'categorization',
  fillBlank: 'fill-blank',
  richFillBlank: 'rich-fill-blank',
  numeric: 'numeric',
  formula: 'formula',
  essay: 'essay',
  hotSpot: 'hot-spot',
  fileUpload: 'file-upload',
  noInteraction: 'no-interaction',
} as const
