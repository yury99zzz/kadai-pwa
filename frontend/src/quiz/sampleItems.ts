// 開発用の確認画面で使うサンプル問題（全形式）。実データの形（docs/reference/new-quizzes-api/taking-flow.md）に合わせてある。
// 画像は Canvas のホストの公開画像（相対URL・許可ホスト・許可されないホストの3通り）で、表示と置き換えの動作を確かめる。

import type { SessionItem } from './types'

const IMG = '/images/messages/avatar-50.png' // 相対URL → Canvas のURLに直る
const ABS_IMG = 'https://nu.instructure.com/images/messages/avatar-50.png'

const s = (position: number, item: SessionItem['item'], extra: Partial<SessionItem> = {}): SessionItem => ({
  position,
  question_number: position,
  points_possible: 2,
  required: null,
  quiz_entry_id: String(100 + position),
  item,
  ...extra,
})

export const SAMPLE_ITEMS: SessionItem[] = [
  // 選択肢の並びはサーバーが決めた順（position と一致しない＝シャッフルされた状態）のまま表示する
  s(1, {
    id: '1',
    item_body: `<p>図は断面の例です。<img src="${IMG}" alt="断面図の例"> 図中の矢印が示すものを選んでください。</p><p>許可されない画像：<img src="https://evil.example.com/x.png" alt="外部の画像"></p>`,
    interaction_type: { slug: 'choice', name: '選択式' },
    interaction_data: {
      choices: [
        { id: 'c3', position: 3, item_body: '<p>引張力 <sup>2</sup></p>' },
        { id: 'c1', position: 1, item_body: `<p>圧縮力 <img src="${ABS_IMG}" alt="アイコン"></p>` },
        { id: 'c2', position: 2, item_body: '<p>せん断力</p>' },
        { id: 'c4', position: 4, item_body: '<p>曲げモーメント</p>' },
      ],
    },
    properties: { shuffle_rules: { choices: { shuffled: true } } },
  }),
  s(2, {
    id: '2',
    item_body: '<p>次のうち、正しいものをすべて選んでください。</p>',
    interaction_type: { slug: 'multi-answer', name: '複数選択' },
    interaction_data: {
      choices: [
        { id: 'm1', position: 1, item_body: '<p>鋼は降伏点をもつ</p>' },
        { id: 'm2', position: 2, item_body: '<p>コンクリートは引張に強い</p>' },
        { id: 'm3', position: 3, item_body: '<p>ヤング係数は材料定数である</p>' },
      ],
    },
  }),
  s(3, {
    id: '3',
    item_body: '<p>静定構造物は、つり合い条件だけで反力が求まる。</p>',
    interaction_type: { slug: 'true-false', name: '○×' },
    interaction_data: { true_choice: '正しい', false_choice: '誤り' },
  }),
  s(4, {
    id: '4',
    item_body: '<p>計算の手順を正しい順に並べてください。</p>',
    interaction_type: { slug: 'ordering', name: '並べ替え' },
    interaction_data: {
      choices: {
        o1: { id: 'o1', item_body: '<p>反力を求める</p>' },
        o2: { id: 'o2', item_body: '<p>断面力を求める</p>' },
        o3: { id: 'o3', item_body: '<p>応力を求める</p>' },
      },
      shuffled_order: ['o3', 'o1', 'o2'],
    },
  }),
  s(5, {
    id: '5',
    item_body: '<p>左の語と対応するものを選んでください。</p>',
    interaction_type: { slug: 'matching', name: '組み合わせ' },
    interaction_data: {
      questions: [
        { id: 'q1', item_body: '<p>弾性</p>' },
        { id: 'q2', item_body: '<p>塑性</p>' },
      ],
      answers: ['除荷すると元に戻る', '除荷しても残る'],
    },
  }),
  s(6, {
    id: '6',
    item_body: '<p>次の語を、当てはまる分類に分けてください。</p>',
    interaction_type: { slug: 'categorization', name: 'カテゴリ分け' },
    interaction_data: {
      category_order: ['k1', 'k2'],
      categories: { k1: { id: 'k1', item_body: '荷重' }, k2: { id: 'k2', item_body: '材料' } },
      distractors: { d1: { id: 'd1', item_body: '自重' }, d2: { id: 'd2', item_body: '鋼' }, d3: { id: 'd3', item_body: '風' } },
    },
  }),
  // 実データと同じ書式：空欄は問題文の中の空の span（id="blank_<空欄ID>"）
  s(7, {
    id: '7',
    item_body:
      '<p><b>問</b> 単価は <span id="blank_b-0001"></span> 円で、総額は <span id="blank_b-0002"></span> 円です。</p>',
    interaction_type: { slug: 'rich-fill-blank', name: '穴埋め（プルダウン）' },
    interaction_data: {
      blanks: [
        { id: 'b-0001', answer_type: 'dropdown', choices: [{ id: 'x1', position: 1, item_body: '39,800 [t]' }, { id: 'x2', position: 2, item_body: '40,000 [t]' }] },
        { id: 'b-0002', answer_type: 'dropdown', choices: [{ id: 'y1', position: 1, item_body: '1,200' }, { id: 'y2', position: 2, item_body: '2,400' }] },
      ],
    },
    properties: { shuffle_rules: { blanks: { children: { '0': { children: { choices: { shuffled: true } } } } } } },
  }),
  s(8, {
    id: '8',
    item_body: '<p>水の化学式は <span id="blank_b-0003"></span> です。</p>',
    interaction_type: { slug: 'fill-blank', name: '穴埋め' },
    interaction_data: { blanks: [{ id: 'b-0003', answer_type: 'openEntry' }] },
  }),
  s(9, {
    id: '9',
    item_body: '<p>円周率を小数第2位まで答えてください。</p>',
    interaction_type: { slug: 'numeric', name: '数値' },
    interaction_data: {},
  }),
  s(10, {
    id: '10',
    item_body: '<p>この問題の考え方を説明してください。</p>',
    interaction_type: { slug: 'essay', name: '記述' },
    interaction_data: { rce: true },
  }),
  s(11, {
    id: '11',
    item_body: '<p>画像の中で、支点の位置をタップしてください。</p>',
    interaction_type: { slug: 'hot-spot', name: 'ホットスポット' },
    interaction_data: { image_url: ABS_IMG, hotspots_count: 1 },
  }),
  s(12, {
    id: '12',
    item_body: '<p>レポートのファイルを提出してください。</p>',
    interaction_type: { slug: 'file-upload', name: 'ファイル提出' },
    interaction_data: { restrict_count: false, files_count: '1' },
  }),
  s(
    13,
    {
      id: '13',
      item_body: '<p>文章を読んで、筆者の主張に最も近いものを選んでください。</p>',
      interaction_type: { slug: 'choice', name: '選択式' },
      interaction_data: { choices: [{ id: 'p1', position: 1, item_body: 'A' }, { id: 'p2', position: 2, item_body: 'B' }] },
    },
    { stimulus: { title: '長文', body: '<p>共通の文章がここに入ります。複数の問題から参照されます。</p>' } },
  ),
  s(14, {
    id: '14',
    item_body: '<p>知らない形式の問題。</p>',
    interaction_type: { slug: 'brand-new-type', name: '新しい形式' },
    interaction_data: {},
  }),
]
