// 由 packages/design-tokens/build-tokens.mjs 自动生成，请勿手工修改
import type { Config } from 'tailwindcss';

const preset: Partial<Config> = {
  theme: {
    extend: {
      colors: {
        // 全站页面底色。禁止用纯白作页面底。
        "paper": "var(--color-paper)",
        // 卡片、面板、表格行底色。
        "surface": "var(--color-surface)",
        // 内嵌区、代码块、输入框内底、表格斑马行。
        "surface-sunken": "var(--color-surface-sunken)",
        // 列表行与图元 hover 背景。
        "surface-hover": "var(--color-surface-hover)",
        // 选中行背景（accent 的 8% 洗色）。
        "surface-selected": "var(--color-surface-selected)",
        // 1px 结构细线、表格横线。仅装饰，对比度 1.24:1。
        "line": "var(--color-line)",
        // 控件可见边界。对比度 3.5:1，输入框/复选/滑块必须用这个。
        "line-strong": "var(--color-line-strong)",
        // 正文与标题。对纸底 16.9:1。
        "ink": "var(--color-ink)",
        // 次级文字、说明、图例。对纸底 5.3:1。文字最浅档。
        "ink-muted": "var(--color-ink-muted)",
        // 仅禁用态，必须配 aria-disabled。
        "ink-disabled": "var(--color-ink-disabled)",
        // 深底上的文字。
        "ink-inverse": "var(--color-ink-inverse)",
        // 深墨蓝。主按钮、链接、选中态、图表主轴。对纸底 11.2:1。
        "accent": "var(--color-accent)",
        // 主按钮 hover、链接 hover。对纸底 7.6:1。
        "accent-hover": "var(--color-accent-hover)",
        // 主按钮 active。
        "accent-pressed": "var(--color-accent-pressed)",
        // 证据高亮底、选中行底。浅到可与正文共存。
        "accent-wash": "var(--color-accent-wash)",
        // 证据高亮的下划线与左边线。
        "accent-line": "var(--color-accent-line)",
        // 琥珀语义文字（深赭）。对纸底 6.0:1。仅用于『建议 · 需人工判断』。
        "judgment": "var(--color-judgment)",
        // 琥珀标签底。永远不用于大块填充。
        "judgment-wash": "var(--color-judgment-wash)",
        // 琥珀标签描边。
        "judgment-line": "var(--color-judgment-line)",
        // 成功。对纸底 6.0:1。低频使用。
        "success": "var(--color-success)",
        // 成功徽标底。
        "success-wash": "var(--color-success-wash)",
        // 警示图元（图标、点、条）。对纸底 4.7:1。
        "warn": "var(--color-warn)",
        // 警示文字。对纸底 6.3:1，对警示洗色 5.7:1。
        "warn-text": "var(--color-warn-text)",
        // 警示徽标底。
        "warn-wash": "var(--color-warn-wash)",
        // 危险。文字与图元通用。对纸底 8.5:1。
        "danger": "var(--color-danger)",
        // 危险徽标底。
        "danger-wash": "var(--color-danger-wash)",
        // 中性徽标底（已完成、待开始）。
        "neutral-badge": "var(--color-neutral-badge)",
        // 失败率 < 5%。暖石。标签用 ink，14.0:1。
        "seq-1": "var(--color-seq-1)",
        // 5% ≤ 失败率 < 15%。沙。标签用 ink，11.0:1。
        "seq-2": "var(--color-seq-2)",
        // 15% ≤ 失败率 < 30%。陶土。标签用 ink，7.0:1。
        "seq-3": "var(--color-seq-3)",
        // 30% ≤ 失败率 < 45%。赤陶。标签改白，4.6:1。
        "seq-4": "var(--color-seq-4)",
        // 45% ≤ 失败率 < 60%。砖。标签用白，6.9:1。
        "seq-5": "var(--color-seq-5)",
        // 失败率 ≥ 60%。绛。标签用白，11.2:1。
        "seq-6": "var(--color-seq-6)",
        // 墨蓝。对纸底 13.0:1。
        "cat-1": "var(--color-cat-1)",
        // 天青。4.2:1。
        "cat-2": "var(--color-cat-2)",
        // 松石。5.6:1。
        "cat-3": "var(--color-cat-3)",
        // 赭石。3.9:1。
        "cat-4": "var(--color-cat-4)",
        // 朱砂。6.1:1。
        "cat-5": "var(--color-cat-5)",
        // 绛紫。6.9:1。
        "cat-6": "var(--color-cat-6)",
        // 黛紫。8.6:1。
        "cat-7": "var(--color-cat-7)",
        // 褐。6.3:1。
        "cat-8": "var(--color-cat-8)",
        // 『其他』固定灰。任何情况下不参与轮转。
        "cat-other": "var(--color-cat-other)",
      },
      fontFamily: {
        // 标题与报告正文。拉丁来自 next/font/google，中文走系统宋体栈，不引入中文字体文件。
        "display": "var(--font-display)",
        // 全部界面控件与表格。
        "ui": "var(--font-ui)",
        // 会话 ID、正则、时间戳、公式。禁止用于 KPI 数字。
        "mono": "var(--font-mono)",
      },
      fontSize: {
        // 键位提示、图表轴标签、表格元信息。字距 0.01em。
        "2xs": ["11px",{"lineHeight":"16px"}],
        // 徽标、图例、KPI 副标题、区块计数。
        "xs": ["12px",{"lineHeight":"18px"}],
        // 表格正文、次要表单、卡片描述。
        "sm": ["13px",{"lineHeight":"20px"}],
        // 界面默认字号。任何未指定的文本都用它。
        "base": ["14px",{"lineHeight":"22px"}],
        // 会话正文、报告导语、评测用例 input。
        "md": ["16px",{"lineHeight":"28px"}],
        // 区块标题、报告导语（衬线）。
        "lg": ["20px",{"lineHeight":"30px"}],
        // 页面主标题 H1（衬线）。
        "xl": ["24px",{"lineHeight":"32px"}],
        // 报告封面标题。
        "2xl": ["32px",{"lineHeight":"40px"}],
        // KPI 数字（衬线 + 表格数字）。
        "3xl": ["40px",{"lineHeight":"44px"}],
        // 全局唯一焦点数字，只允许出现在 /overview 的失败率上。
        "4xl": ["56px",{"lineHeight":"56px"}],
      },
      fontWeight: {
        // 正文。
        "regular": "var(--weight-regular)",
        // 控件文字、表格列头、次级强调。
        "medium": "var(--weight-medium)",
        // 标题与数字。不使用 700 及以上。
        "semi": "var(--weight-semi)",
      },
      letterSpacing: {
        // 仅用于 24px 以上的拉丁标题；中文标题不设字距。
        "display": "var(--tracking-display)",
      },
      spacing: {
        "0": "var(--space-0)",
        "1": "var(--space-1)",
        "2": "var(--space-2)",
        "3": "var(--space-3)",
        "4": "var(--space-4)",
        "5": "var(--space-5)",
        "6": "var(--space-6)",
        "7": "var(--space-7)",
        "8": "var(--space-8)",
        "9": "var(--space-9)",
        "10": "var(--space-10)",
        "11": "var(--space-11)",
        "12": "var(--space-12)",
        "13": "var(--space-13)",
        "gutter": "var(--gutter)",
      },
      width: {
        "sidebar-w": "var(--sidebar-w)",
        "sidebar-w-collapsed": "var(--sidebar-w-collapsed)",
        "rail-w": "var(--rail-w)",
      },
      maxWidth: {
        "content-max": "var(--content-max)",
        "reading-col": "var(--reading-col)",
      },
      height: {
        "contextbar-h": "var(--contextbar-h)",
        "tabbar-h": "var(--tabbar-h)",
        "pageheader-h": "var(--pageheader-h)",
        "sectionheader-h": "var(--sectionheader-h)",
        "toolbar-h": "var(--toolbar-h)",
        "row-comfortable": "var(--row-comfortable)",
        "row-compact": "var(--row-compact)",
      },
      borderRadius: {
        // 标签、脱敏占位、徽标、图表单元格。
        "xs": "var(--radius-xs)",
        // 按钮、输入框、下拉项、表格容器。
        "sm": "var(--radius-sm)",
        // 卡片、面板、弹层。全站最大圆角。禁止 8px 以上与全圆。
        "md": "var(--radius-md)",
      },
      boxShadow: {
        // 下拉、Popover、Tooltip。唯一允许出现在静态区块之外的阴影。
        "popover": "var(--shadow-popover)",
        // Dialog、命令面板。卡片/KPI/表格/面板一律 0 阴影。
        "modal": "var(--shadow-modal)",
      },
      transitionDuration: {
        // hover、按钮按下、颜色变化。
        "fast": "var(--duration-fast)",
        // 选中、展开、列表重排（FLIP）。
        "base": "var(--duration-base)",
        // 面板滑入、下钻过渡、Dialog 进出。
        "slow": "var(--duration-slow)",
      },
      transitionTimingFunction: {
        // 全站唯一缓动。禁止 ease-in-out 与弹簧曲线。
        "standard": "var(--ease-standard)",
      },
      zIndex: {
        "base": "var(--z-base)",
        "sticky": "var(--z-sticky)",
        "header": "var(--z-header)",
        "popover": "var(--z-popover)",
        "overlay": "var(--z-overlay)",
        "modal": "var(--z-modal)",
        "toast": "var(--z-toast)",
        "tooltip": "var(--z-tooltip)",
        "command": "var(--z-command)",
      },
    },
  },
};

export default preset;
