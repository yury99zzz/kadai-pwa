import { describe, expect, it } from 'vitest'

import { isAllowedImageHost, plainText, resolveImageSrc, splitBlanks } from './html'

const BASE = 'https://nu.instructure.com'

describe('splitBlanks', () => {
  it('空欄の印で問題文を分ける（実データと同じ書式）', () => {
    const html = '<p><b>問1</b> 価格は <span id="blank_d5c2364f-5b3d-472d-9d23-c4c4e79be64b"></span> 円で、<span id="blank_ed62b7ed-4620-49d2-8727-31ddfb194445"></span> です</p>'
    const seg = splitBlanks(html)
    expect(seg.map((s) => s.kind)).toEqual(['html', 'blank', 'html', 'blank', 'html'])
    expect(seg[1]).toEqual({ kind: 'blank', id: 'd5c2364f-5b3d-472d-9d23-c4c4e79be64b' })
    expect(seg[3]).toEqual({ kind: 'blank', id: 'ed62b7ed-4620-49d2-8727-31ddfb194445' })
    // 分けた部分をつなぐと、空欄の印以外は元のまま
    const joined = seg.map((s) => (s.kind === 'html' ? s.html : '')).join('')
    expect(joined).toBe('<p><b>問1</b> 価格は  円で、 です</p>')
  })

  it('空欄がなければ1つのまとまり', () => {
    expect(splitBlanks('<p>文章</p>')).toEqual([{ kind: 'html', html: '<p>文章</p>' }])
    expect(splitBlanks('')).toEqual([])
  })

  it('空欄が先頭・末尾にあっても欠けない', () => {
    const seg = splitBlanks('<span id="blank_a"></span>中<span id="blank_b"> </span>')
    expect(seg).toEqual([
      { kind: 'blank', id: 'a' },
      { kind: 'html', html: '中' },
      { kind: 'blank', id: 'b' },
    ])
  })

  it('中身のある span は空欄の印ではない', () => {
    expect(splitBlanks('<span id="blank_x">本文</span>')).toEqual([{ kind: 'html', html: '<span id="blank_x">本文</span>' }])
  })
})

describe('resolveImageSrc', () => {
  it('相対URLは Canvas のURLに直す（図・数式の画像）', () => {
    expect(resolveImageSrc('/courses/1/files/2/preview?verifier=abc', BASE)).toBe('https://nu.instructure.com/courses/1/files/2/preview?verifier=abc')
    expect(resolveImageSrc('/equation_images/x%5E2', BASE)).toBe('https://nu.instructure.com/equation_images/x%5E2')
  })

  it('許可ホストの https だけ通す', () => {
    expect(resolveImageSrc('https://nu.instructure.com/a.png', BASE)).toBe('https://nu.instructure.com/a.png')
    expect(resolveImageSrc('https://d123.cloudfront.net/a.png', BASE)).toBe('https://d123.cloudfront.net/a.png')
    expect(resolveImageSrc('https://instructure-uploads-apse1.s3.amazonaws.com/a.png', BASE)).not.toBeNull()
    expect(resolveImageSrc('https://evil.example.com/a.png', BASE)).toBeNull()
    expect(resolveImageSrc('https://nu.instructure.com.evil.example/a.png', BASE)).toBeNull()
  })

  it('http・javascript・data・空は通さない', () => {
    for (const bad of ['http://nu.instructure.com/a.png', 'javascript:alert(1)', 'data:image/png;base64,AAAA', '', '   ', '//evil.example.com/a.png']) {
      expect(resolveImageSrc(bad, BASE)).toBeNull()
    }
  })
})

describe('isAllowedImageHost', () => {
  it('末尾一致で判定する（似た名前は通さない）', () => {
    expect(isAllowedImageHost('nu.instructure.com', 'nu.instructure.com')).toBe(true)
    expect(isAllowedImageHost('x.instructure.com', 'nu.instructure.com')).toBe(true)
    expect(isAllowedImageHost('instructure.com.evil.net', 'nu.instructure.com')).toBe(false)
    expect(isAllowedImageHost('notinstructure.com', 'nu.instructure.com')).toBe(false)
  })
})

describe('plainText', () => {
  it('タグを外して文字だけにする', () => {
    expect(plainText('<p>39,800 <sup>2</sup></p><br>円&nbsp;&amp;')).toBe('39,800 2 円 &')
  })
})
