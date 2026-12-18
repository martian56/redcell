# Contributor stack shortcuts. Each target is one docker compose command; see the
# README for the raw commands if you do not have make.
DC = docker compose -f docker-compose.dev.yml

.PHONY: up down logs ps migrate seed reset

up:
	$(DC) up -d

down:
	$(DC) down

logs:
	$(DC) logs -f --tail=100 $(s)

ps:
	$(DC) ps

migrate:
	$(DC) run --rm migrate

seed:
	$(DC) exec api rc seed --demo

reset:
	$(DC) down -v --remove-orphans
