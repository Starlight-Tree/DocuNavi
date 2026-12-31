import { useEffect, useRef, useState } from 'react';
import type { KeyboardEvent, RefObject } from 'react';

interface MenuOptions {
  /** ↑↓ で移動する項目のセレクター（メニューの中で探す）。 */
  items: string;
  /**
   * 開いたときにフォーカスを置く項目のセレクター。先に書いたものから順に試す。
   * 1 本のセレクターに「,」でつながない（文書順で先に一致した項目になり、選ばれている項目が 2 番目以降でも先頭に行く）。
   */
  focusOnOpen: readonly string[];
  /** Home / End で、先頭・末尾の項目へ移る。 */
  homeEnd?: boolean;
  /** この中を押しても閉じない範囲。渡さなければ、メニューとボタン。 */
  rootRef?: RefObject<HTMLElement | null>;
}

/** ボタンで開くメニューの開閉。外側を押すか Esc・Tab で閉じ、↑↓ で項目を移る。`menuRef` はメニュー、`buttonRef` は開くボタンに付ける。 */
export function useMenu<Menu extends HTMLElement>({ items, focusOnOpen, homeEnd = false, rootRef }: MenuOptions) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<Menu>(null);

  useEffect(() => {
    if (!open) return;
    for (const selector of focusOnOpen) {
      const node = menuRef.current?.querySelector<HTMLElement>(selector);
      if (!node) continue;
      node.focus();
      break;
    }
    const onPointer = (event: MouseEvent) => {
      const node = event.target as Node;
      const inside = rootRef
        ? rootRef.current?.contains(node)
        : menuRef.current?.contains(node) || buttonRef.current?.contains(node);
      if (!inside) setOpen(false);
    };
    document.addEventListener('mousedown', onPointer);
    return () => document.removeEventListener('mousedown', onPointer);
    // 開いた・閉じたときだけ動かす（ほかの値は、部品ごとに固定）
  }, [open]);

  /** 閉じる。`restore` なら、フォーカスをボタンへ戻す。 */
  const close = (restore: boolean) => {
    setOpen(false);
    if (restore) buttonRef.current?.focus();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    const nodes = [...(menuRef.current?.querySelectorAll<HTMLElement>(items) ?? [])];
    const index = nodes.findIndex((n) => n === document.activeElement);
    if (event.key === 'Escape') {
      event.preventDefault();
      close(true);
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      nodes[(index + (event.key === 'ArrowDown' ? 1 : -1) + nodes.length) % nodes.length]?.focus();
    } else if (homeEnd && (event.key === 'Home' || event.key === 'End')) {
      event.preventDefault();
      nodes[event.key === 'Home' ? 0 : nodes.length - 1]?.focus();
    } else if (event.key === 'Tab') {
      close(false);
    }
  };

  return { open, setOpen, buttonRef, menuRef, close, handleKeyDown };
}
