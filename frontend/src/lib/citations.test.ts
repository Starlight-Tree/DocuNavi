import { describe, expect, it } from 'vitest';
import { hideOpenCitation, stripCitations } from './citations';

describe('hideOpenCitation と stripCitations', () => {
  it('根拠の語句の中に「」があっても、引用を本文に残さない', () => {
    const quoted = '[1「最も注目されているのは「ザーハリアン文明」と呼ばれる種族です。」]';
    expect(stripCitations(`遺跡です${quoted}。続きです[2]。`)).toBe('遺跡です。続きです。');
    expect(hideOpenCitation('遺跡です[1「最も注目されているのは「ザーハリアン文明」と呼ばれ')).toBe('遺跡です');
    expect(hideOpenCitation(`遺跡です${quoted}`)).toBe(`遺跡です${quoted}`);
  });

  it('生成の途中の、閉じていない引用だけを末尾から除く', () => {
    expect(hideOpenCitation('回答です[')).toBe('回答です');
    expect(hideOpenCitation('回答です[1')).toBe('回答です');
    expect(hideOpenCitation('回答です[1「根拠の')).toBe('回答です');
    expect(hideOpenCitation('回答です[1「根拠」')).toBe('回答です');
    expect(hideOpenCitation('回答です[1]')).toBe('回答です[1]');
    expect(hideOpenCitation('回答です[1]。続き')).toBe('回答です[1]。続き');
  });

  it('コピー用に、引用を消す', () => {
    expect(stripCitations('A[1「根拠」]。B[2][3]。')).toBe('A。B。');
  });
});
