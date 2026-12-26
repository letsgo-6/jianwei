import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: '见微 · 对话分析工作台',
  description: '一万条对话，一个结论。',
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body className="min-h-screen bg-paper text-ink font-ui antialiased">
        {children}
      </body>
    </html>
  );
}
