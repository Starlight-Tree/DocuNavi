import { useId, useRef } from 'react';
import { useMenu } from '../hooks/useMenu';

export interface ChipSelectOption {
  /** 選択肢の値（空文字も可）。 */
  value: string;
  label: string;
  /** 右端に出す件数。無ければ出さない。 */
  count?: number | undefined;
}

interface ChipSelectProps {
  /** チップの左の名前（「対象」など）。メニューの名前にもなる。 */
  label: string;
  value: string;
  options: ChipSelectOption[];
  onSelect: (value: string) => void;
  /** 値を選んでいる（絞り込み中）ときの強調。 */
  active?: boolean;
}

/**
 * 「ラベル 値 ▾」のチップと、その真下に開く選択肢のメニュー（OS 標準の select は、位置・色を変えられないので置き換えた）。
 * 作りは入力欄の回答対象（ScopePicker）と同じ: メニューは menuitemradio。開いたら選択中の項目にフォーカス、↑↓ Home End で移動、Esc で閉じてチップへ戻る。
 */
export function ChipSelect({ label, value, options, onSelect, active = false }: ChipSelectProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const { open, setOpen, buttonRef, menuRef, close, handleKeyDown } = useMenu<HTMLUListElement>({
    items: '[role="menuitemradio"]',
    focusOnOpen: ['[aria-checked="true"]'],
    homeEnd: true,
    rootRef,
  });
  const menuId = useId();
  const current = options.find((o) => o.value === value);
  // チップには値の名前だけを出す（件数は、見出しの「N件の資料」・「検索結果 N件」と重なる）。件数は、メニューの各項目とツールチップで読める
  const text = current?.label ?? '';
  const title = current ? (current.count !== undefined ? `${current.label} (${current.count})` : current.label) : undefined;

  return (
    <div ref={rootRef} className="chip-select" data-active={active}>
      <button
        ref={buttonRef}
        type="button"
        className="chip-select-button"
        data-value={value}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        title={title}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="document-filter-label">{label}</span>
        <span className="chip-select-value">{text}</span>
        <span className="chip-select-caret" aria-hidden="true">
          ▾
        </span>
      </button>
      {open && (
        <ul ref={menuRef} id={menuId} role="menu" aria-label={label} className="chip-select-menu" onKeyDown={handleKeyDown}>
          {options.map((option) => {
            const checked = option.value === value;
            return (
              <li key={option.value} role="none">
                <button
                  type="button"
                  role="menuitemradio"
                  aria-checked={checked}
                  data-value={option.value}
                  className="chip-select-item"
                  onClick={() => {
                    close(true);
                    if (!checked) onSelect(option.value);
                  }}
                >
                  <span className="chip-select-check" aria-hidden="true">
                    {checked ? '✓' : ''}
                  </span>
                  <span className="chip-select-item-label">{option.label}</span>
                  {option.count !== undefined && <span className="chip-select-count">{option.count}</span>}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
