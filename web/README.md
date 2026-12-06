# Growth Gap Workbench (`web/`)

Next.js 16.5 (React 19 + Tailwind CSS v4) local operator UI for `poc-03-growth-gap`.

## Run Locally

```bash
npm install
npm run dev -- -p 3033
```

Or build and start the production server:

```bash
npm run build
npm run start -- -p 3033
```

Open `http://localhost:3033`. Ensure `../poc-03-growth-gap/.venv` and `.env` are configured before launching live runs from the UI.

## Checks

```bash
npm run lint
npx tsc --noEmit
npm run build
```

See [PRODUCT.md](PRODUCT.md) and [DESIGN.md](DESIGN.md) for product behavior and visual guidelines.
