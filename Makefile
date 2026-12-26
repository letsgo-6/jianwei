.PHONY: up down seed demo dev test lint migrate tokens

up:
	docker compose up --build --wait

down:
	docker compose down

seed:
	@echo "正在生成 100 条精选示例报告..."
	docker compose exec -T api python -m scripts.seed_demo --fixture /app/demo-fixtures/demo_100.jsonl

demo:
	@echo "见微 · 预置示例报告已就绪："
	@echo "  工作台首页：http://127.0.0.1:3000/"
	@echo "  示例报告概览：http://127.0.0.1:3000/jobs/demo/overview"
	@echo "  提示：如未启动服务，请先执行 make up 或 powershell -ExecutionPolicy Bypass -File scripts/dev.ps1"

tokens:
	node packages/design-tokens/build-tokens.mjs

migrate:
	cd services/api && alembic upgrade head

lint:
	cd services/api && ruff check app tests scripts && lint-imports
	cd apps/web && npm run typecheck

test:
	cd services/api && pytest tests -v

dev:
	@echo "请使用 Docker (make up) 或在 Windows 下运行 powershell -ExecutionPolicy Bypass -File scripts/dev.ps1"
