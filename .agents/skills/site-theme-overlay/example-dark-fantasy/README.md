# Пример: тема «Dark Fantasy Castle» (сервис Lorebook)

- `castle.css` — вся тема, подключается после основного CSS приложения.
- Подключение в точке входа (React/Vite):
  ```ts
  import '@fontsource/lora/400.css'
  import '@fontsource/cormorant-sc/700.css'
  import '@fontsource/cormorant-garamond/600.css'
  import '@fontsource/cormorant-garamond/700.css'
  import './castle.css'
  ```
- `tex/` — текстуры CC0 с ambientCG (тонированы, webp), SVG-уголки и сигил — нарисованы вручную.
- `emblem.svg` — логотип вместо прежнего.
- `bg-book.jpg` — фото раскрытой книги на чёрном фоне (слой `#root::before` в `castle.css`).
