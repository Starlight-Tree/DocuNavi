'use client';

import dynamic from 'next/dynamic';

// 画面はブラウザーだけで描く SPA にする
const Root = dynamic(() => import('../src/Root'), { ssr: false });

export default function ClientApp() {
  return <Root />;
}
