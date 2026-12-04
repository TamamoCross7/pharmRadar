# Frontend Guidelines (React / TypeScript / Vite)

> 仅在读写 `frontend/` 下文件时适用。所有命令均在 `frontend/` 目录下执行。

## Code Standards
- 仅使用 React 函数式组件与 Hooks；TypeScript 开启严格模式，**严禁使用 `any`**（未知类型用 `unknown` + Zod 校验收窄）。
- 状态管理边界：服务端数据请求与缓存统一使用 **TanStack Query**（禁止在 `useEffect` 里手写 `fetch` + `useState` 管理接口状态）；全局客户端 UI 状态使用 Zustand/Context。
- 图标统一使用 `lucide-react`，禁止在界面正文或按钮中直接写 Emoji 充当 UI 图标。

## UI & Interaction Checklist
- 所有异步数据组件必须完整处理 4 种状态：`Loading`（骨架屏/Spinner）、`Empty`（空状态引导）、`Error`（带重试按钮）、`Success`。
- 受控表单与搜索框注意兼容中文/日文输入法（IME composition），不要在 `onChange` 中粗暴同步重写光标位置或做会打断组词的格式化。
- 优先使用 Tailwind 工具类实现响应式布局，保持语义化 HTML（可点击交互用 `<button>`，导航用 `<a>`/`<Link>`），确保键盘 Tab 可聚焦。

## Completion Criteria
- 修改完前端代码后，必须运行 `pnpm typecheck` 与 `pnpm lint` 确保零报错，再通过浏览器工具实际查看页面效果。

## UI 与生物医药数据展示规范

- **信息密度与可读性**：面向新药研发与投研场景，关键临床终点指标（`OS`、`PFS`、`ORR`、`DoR`、`HR`、`TRAE`）与试验入组数使用等宽/表格对齐数字（`tabular-nums`）。
- **状态与证据分级**：对监管获批、临床推进、Clinical Hold/终止预警及文献证据等级使用语义化徽章（Badge）区分，保持视觉层级克制、对比度达标。
- **组件职责分离**：数据请求与转换逻辑放在 `hooks/` 或 `api/` 中，UI 组件保持纯展示与交互职责。

## 验收命令

```powershell
npm run lint
npx tsc --noEmit
npm run build
```
