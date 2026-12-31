# Contributor stack shortcuts. Each target is one docker compose command; see the
# README for the raw commands if you do not have make.
DC = docker compose -f docker-compose.dev.yml

.PHONY: up down logs ps migrate seed reset help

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

help:
	@printf '  %-10s %s\n' \
		'up'      'Start the dev stack in the background' \
		'down'    'Stop the dev stack, keeping data' \
		'logs'    'Follow logs (use s=<service> for one service)' \
		'ps'      'Show service status' \
		'migrate' 'Install deps, run migrations and seed' \
		'seed'    'Add demo data to a fresh database' \
		'reset'   'Stop the stack and delete dev database and files' \
		'help'    'Show this help message'
