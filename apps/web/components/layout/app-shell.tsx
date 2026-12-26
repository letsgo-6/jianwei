'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  ClipboardCheck,
  Database,
  FileUp,
  HelpCircle,
  LayoutDashboard,
  Settings,
} from 'lucide-react';
import { Suspense, useState, type ReactNode } from 'react';
import { CommandPalette } from '@/components/layout/command-palette';

interface NavItem {
  href: string;
  label: string;
  icon: typeof LayoutDashboard;
  match: (pathname: string) => boolean;
}

const NAV_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: '分析',
    items: [
      {
        href: '/',
        label: '工作台',
        icon: LayoutDashboard,
        match: (p) =>
          p === '/' || p.startsWith('/jobs') || p.startsWith('/conversations'),
      },
      {
        href: '/import',
        label: '导入',
        icon: FileUp,
        match: (p) => p.startsWith('/import'),
      },
    ],
  },
  {
    title: '资产',
    items: [
      {
        href: '/datasets',
        label: '数据集',
        icon: Database,
        match: (p) => p.startsWith('/datasets'),
      },
      {
        href: '/evals',
        label: '评测集',
        icon: ClipboardCheck,
        match: (p) => p.startsWith('/evals'),
      },
    ],
  },
  {
    title: '设置',
    items: [
      {
        href: '/settings',
        label: '设置',
        icon: Settings,
        match: (p) => p.startsWith('/settings'),
      },
    ],
  },
];

/** 全局应用外壳：224px 侧栏（1024-1279 折叠 56px 图标栏；<1024 阻断提示）。 */
export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [helpOpen, setHelpOpen] = useState(false);
  const [shortcutOpen, setShortcutOpen] = useState(false);

  return (
    <>
      {/* < 1024px 窄屏阻断页（04 §9） */}
      <div className="flex min-h-screen items-center justify-center bg-paper p-6 lg:hidden">
        <div className="w-full max-w-[480px] rounded-md border border-line bg-surface p-8">
          <h1 className="font-display text-xl font-semi text-ink">见微</h1>
          <p className="mt-3 text-base text-ink-muted">
            这个工作台需要至少 1024px 宽的窗口，以完整阅读多维意图地图与原始对话证据。
          </p>
        </div>
      </div>

      {/* >= 1024px 正常应用外壳 */}
      <div className="hidden min-h-screen bg-paper lg:grid lg:grid-cols-[56px_1fr] xl:grid-cols-[224px_1fr]">
        <aside className="sticky top-0 flex h-screen flex-col border-r border-line bg-paper px-2 xl:px-4">
          <div className="flex h-12 items-center px-2">
            <Link
              href="/"
              className="font-display text-lg font-semi text-ink transition-colors duration-fast hover:text-accent"
              title="见微 · 一万条对话，一个结论"
            >
              <span className="xl:hidden">微</span>
              <span className="hidden xl:inline">见微</span>
            </Link>
          </div>

          <nav className="flex-1 overflow-y-auto py-2" aria-label="主导航">
            {NAV_GROUPS.map((group) => (
              <div key={group.title} className="mt-5 first:mt-1">
                <div
                  className="mb-1.5 hidden px-2 text-2xs font-medium tracking-[0.06em] text-ink-muted xl:block"
                  aria-hidden="true"
                >
                  {group.title}
                </div>
                <ul className="space-y-1">
                  {group.items.map((item) => {
                    const active = item.match(pathname);
                    const Icon = item.icon;
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          title={item.label}
                          aria-current={active ? 'page' : undefined}
                          className={`relative flex h-9 items-center gap-2.5 rounded-sm px-2.5 text-base transition-colors duration-fast ${
                            active
                              ? 'bg-surface-selected font-medium text-ink before:absolute before:bottom-1.5 before:left-0 before:top-1.5 before:w-[3px] before:bg-ink'
                              : 'text-ink-muted hover:bg-surface-hover hover:text-ink'
                          }`}
                        >
                          <Icon className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                          <span className="hidden truncate xl:inline">{item.label}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </nav>

          <div className="relative border-t border-line py-2">
            <button
              type="button"
              onClick={() => setHelpOpen((v) => !v)}
              className="flex h-9 w-full items-center gap-2.5 rounded-sm px-2.5 text-sm text-ink-muted transition-colors duration-fast hover:bg-surface-hover hover:text-ink"
              title="帮助与施工进度"
            >
              <HelpCircle className="h-4 w-4 shrink-0" strokeWidth={1.75} />
              <span className="hidden xl:inline">帮助</span>
            </button>
            {helpOpen ? (
              <div className="absolute bottom-12 left-2 z-popover w-64 rounded-md border border-line bg-surface p-4 shadow-popover">
                <p className="text-sm font-medium text-ink">见微 · 对话分析工作台</p>
                <p className="mt-1.5 text-xs text-ink-muted">
                  支持 JSON / JSONL / CSV（最大 200MB）导入脱敏、7 阶段自动分析与聚类下钻、机会排序卡片（Markdown 导出）以及键盘流回归评测集（JSONL / promptfoo.yaml 导出）。
                </p>
                <div className="mt-3 flex items-center justify-between">
                  <button
                    type="button"
                    onClick={() => {
                      setHelpOpen(false);
                      setShortcutOpen(true);
                    }}
                    className="text-xs font-medium text-accent hover:text-accent-hover"
                  >
                    快捷键 (?)
                  </button>
                  <button
                    type="button"
                    onClick={() => setHelpOpen(false)}
                    className="text-xs font-medium text-ink-muted hover:text-ink"
                  >
                    关闭
                  </button>
                </div>
              </div>
            ) : null}
          </div>
        </aside>

        <div className="min-w-0 flex-1">{children}</div>
      </div>

      <Suspense fallback={null}>
        <CommandPalette helpOpen={shortcutOpen} onHelpOpenChange={setShortcutOpen} />
      </Suspense>
    </>
  );
}
