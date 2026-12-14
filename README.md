# 📡 APRS RF DX Bot (Telegram)

Bot de Telegram en Python + Docker que monitorea **APRS-IS** en tiempo real y avisa cuando un nodo (**IGate o Digipeater de cualquier marca o software**) recibe por **RF** una estación lejana (por ejemplo, a más de `100 km`).

Funciona tanto en **chats privados** como en **grupos de Telegram**, para usuarios de **ESP32 CYD APRS**, **Direwolf**, **APRX**, **LoRa APRS**, **Raspberry Pi**, TNCs comerciales o cualquier estación que inyecte o repita tramas en la red APRS.

---

## ✨ Características

- **Universal (sin instalar nada en el nodo):** escucha directamente el flujo oficial de APRS-IS (`rotate.aprs2.net:14580`) usando filtros dinámicos `e/` (IGate), `d/` (Digipeater) y `b/` (baliza propia del nodo).
- **Solo RF real:** valida constructos `qAR` / `qAO` y descarta cualquier paquete proveniente de Internet (`TCPIP`, `TCPXX`, `qAC`, `qAX`).
- **Distingue RF directo vs. vía Digipeater:** permite alertar **solo recepción directa (0 saltos)** — ideal para detectar aperturas de propagación VHF / tropo real — o incluir estaciones recibidas a través de digipeaters.
- **Soporte completo de formatos APRS:** posiciones sin comprimir, comprimidas (Base91 / LoRa) y Mic-E (Yaesu / Kenwood). Excluye objetos/ítems para evitar falsos DX.
- **Auto-detección de QTH:** aprende automáticamente las coordenadas del nodo desde su baliza APRS-IS, o permite fijarlas manualmente con `/qth`.
- **Anti-spam configurable (*cooldown*):** evita alertas repetidas de la misma estación cada pocos minutos, salvo que se aleje significativamente.
- **Detección de satélites (ARISS / RS0ISS):** etiqueta contactos satelitales con 🛰️ y no los descarta por el filtro terrestre de GPS corrupto.
- **Ranking `/top`:** muestra las estaciones RF más lejanas escuchadas en las últimas 24 h (o el período elegido).
- **Bilingüe y multi-unidad (EN/ES + km/mi):** detecta el idioma del usuario de Telegram en el primer uso y permite elegir por chat/grupo idioma (`/lang en|es`) y unidades de distancia (`/units km|mi`).
- **Escala a miles de nodos:** usa filtro quirúrgico `e/` `d/` `b/` hasta 20 nodos y cambia automáticamente a `t/p` si la comunidad suma más nodos en paralelo.
- **Ultraliviano:** 1 solo contenedor Docker (< 50 MB RAM, sin abrir puertos entrantes en tu servidor).

---

## 🤖 Comandos de Telegram

| Comando | Descripción |
|---|---|
| `/follow LU4HNE-10 100` | Avisa cuando `LU4HNE-10` escuche por RF estaciones a `>= 100 km` |
| `/follow LU9HPO-10 80 direct` | Avisa solo si entró **directo por RF** (0 saltos de digipeater) |
| `/distance LU4HNE-10 150` | Cambia el umbral mínimo (acepta sufijos `km` o `mi`, ej. `100mi`) |
| `/units km` / `/units mi` | Cambia las unidades de distancia entre kilómetros (`km`) y millas (`mi`) |
| `/mode LU4HNE-10 direct` | Alterna entre `direct` (0 saltos) y `all` (incluye digis) |
| `/cooldown LU4HNE-10 30` | Enfriamiento anti-spam en minutos por estación (1 a 1440) |
| `/qth LU4HNE-10 -31.4201 -64.1888` | Fija coordenadas manuales del nodo (opcional si el nodo ya baliza) |
| `/nodes` | Muestra todos los nodos monitoreados en el chat actual |
| `/top [horas]` | Ranking de las estaciones RF más lejanas (ej: `/top 24` o `/top 168`) |
| `/unfollow LU4HNE-10` | Deja de monitorear un nodo |
| `/lang en` / `/lang es` | Cambia el idioma del chat o grupo (English / Español) |
| `/status` | Estado de conexión a APRS-IS y estadísticas del bot |
| `/help` | Muestra ayuda rápida y ejemplos |

*(Los alias en español `/seguir`, `/dejar`, `/distancia`, `/modo`, `/silencio`, `/misnodos`, `/estado` y `/ayuda` también siguen funcionando.)*

---

## 🚀 Despliegue rápido en tu VM (Docker)

### 1. Crear el bot en Telegram
1. Abrí Telegram y buscá **`@BotFather`**.
2. Enviá `/newbot`, elegí un nombre (ej. `APRS DX Alertas`) y un usuario terminado en `bot` (ej. `aprs_dx_lu_bot`).
3. Copiá el **token** que te entrega `@BotFather`.
4. *(Opcional para usar en grupos)*: en `@BotFather`, ejecutá `/setprivacy` → elegí tu bot → `Enable` (con privacidad activada el bot igual recibe todos los comandos `/follow`, `/top`, etc. sin leer el resto de la charla del grupo).

### 2. Configurar y levantar con Docker Compose

```bash
git clone https://github.com/lu4hne/aprs-dx-bot.git
cd aprs-dx-bot
cp .env.example .env
nano .env   # Pegar TELEGRAM_BOT_TOKEN y tu APRS_IS_USER (ej: LU4HNE)
docker compose up -d --build
```

### 3. Ver logs en vivo

```bash
docker compose logs -f
```

La base de datos SQLite se guarda de forma persistente en el volumen Docker `aprs_dx_data` (`/app/data/aprs_dx.db`).

---

## 🛠️ Ejecución local (sin Docker) y pruebas

```bash
python -m venv .venv
source .venv/bin/activate   # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python -m bot.main
```

Ejecutar pruebas unitarias:
```bash
pip install pytest
pytest -v
```
