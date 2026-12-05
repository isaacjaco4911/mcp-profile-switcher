# MCP Profile Switcher (`mcp-switch`)

[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![Sin Dependencias](https://img.shields.io/badge/Dependencias-Cero%20(stdlib)-10B981)](#instalación)
[![Licencia: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[English](README.md)

![MCP Profile Switcher Banner](assets/banner.png)

**Cambia, sincroniza, respalda y audita perfiles de servidores MCP entre Claude Code, Claude Desktop, Cursor, Antigravity, Windsurf, Gemini CLI, Codex CLI y `.mcp.json` de proyecto con un solo comando.**

---

## Por qué existe

Cada servidor MCP activo inyecta definiciones de herramientas en la ventana de contexto de tu agente de IA antes de tu primer mensaje. Tener 10–15 servidores MCP encendidos al mismo tiempo quema miles de tokens por chat y vuelve lento a tu agente, pero editar archivos JSON a mano en 4 rutas distintas cada vez es tedioso y riesgoso.

`mcp-profile-switcher` lo resuelve en segundos:
- **Cambio instantáneo de perfiles:** `mcp-switch use lean` (0 servidores) · `mcp-switch use coding` (GitHub + Postgres) · `mcp-switch use web` (Playwright + DevTools).
- **Seguro por defecto:** `--dry-run` muestra exactamente qué cambiará, cada escritura genera un respaldo automático con `rollback` en 1 comando, y respeta todas las demás claves en `~/.claude.json` o `~/.gemini/settings.json`.
- **Auditoría integrada (`doctor`):** detecta JSON malformados, ejecutables faltantes en `PATH`, URLs `/sse` obsoletas, secretos en texto plano (sin imprimir sus valores), sobrecarga de tokens y configuraciones desincronizadas entre agentes.
- **Cero dependencias:** 100% biblioteca estándar de Python 3.9+. Funciona como CLI (`mcp-switch`) y como skill portable (`skills/mcp-profile-switcher/SKILL.md`).

---

## Instalación y Uso Rápido

```bash
git clone https://github.com/isaacjaco4911/mcp-profile-switcher.git
cd mcp-profile-switcher
pip install -e .
```

```bash
# 1. Detectar agentes instalados y servidores MCP activos
mcp-switch scan

# 2. Auditar configuraciones MCP
mcp-switch doctor

# 3. Importar servidores actuales a ~/.mcp-switch/store.json
mcp-switch init

# 4. Crear perfiles enfocados (usa los nombres de servidores importados por `init`)
mcp-switch profile create coding --servers github,postgres
mcp-switch profile list

# 5. Previsualizar y aplicar exactamente el mismo perfil y agentes (crea respaldo automático)
mcp-switch use coding --dry-run
mcp-switch use coding

# 6. Deshacer al instante si algo falla
mcp-switch rollback

# 7. Exportar plantilla sin secretos para compartir en equipo
mcp-switch export --redact --output team_profiles.json
```

> **Pruebas aisladas en PowerShell:** Las opciones globales (`--home`, `--cwd`, `--store`, `--json`) van **antes** del subcomando. Pasa tanto `--home` como `--cwd` para que `.mcp.json` no apunte a tu carpeta actual:
> ```powershell
> mcp-switch --home "$env:TEMP\mcp_test_home" --cwd "$env:TEMP\mcp_test_proj" scan
> ```

---

## Uso como Skill para Agentes de IA (`SKILL.md`)

Copia la carpeta [`skills/mcp-profile-switcher/`](skills/mcp-profile-switcher/SKILL.md) en el directorio de skills de **Claude Code**, **Cursor**, **Codex CLI**, **Antigravity** o **Gemini CLI**.

---

## Pruebas

```bash
python -m unittest discover -s tests -v
```

*(Todas las pruebas se ejecutan en directorios temporales aislados y nunca modifican tus configuraciones reales).*

---

## Más Skills para Agentes IA por Isaac Chavez

Explora mis skills gratuitos y Pro en [Agensi (`agensi.io/creators/isaac-chavez`)](https://agensi.io/creators/isaac-chavez).

## Licencia

[MIT](LICENSE) — Isaac Chavez
