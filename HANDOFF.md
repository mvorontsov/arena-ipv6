# HANDOFF — «добавим глобальные IPv6» (стенд CHR + гайд)

> Файл для продолжения работы в новом чате. Создан: 2026-12-15 ~13:10 UTC.
> Ветка: `arena/913616c3-arena-ipv6` ← main `c4ec693` (PR #1 merged).
> Статус: **задача активна**, стенд потерян после сбросов песочницы, идёт восстановление.

---

## 1. Задача и критерии приёмки

Активный запрос пользователя: **«Ок, теперь добавим глобальные IPv6»**.

- Расширить заглушку **§11 гайда** `internet-gateway-setup.md`
  (`## 11. Этап 9 — Глобальный IPv6 (отдельный этап, когда появятся префиксы)`,
  строки ~718–745) в полноценный этап с командами и чек-листом.
- §10 (ULA, `fd16:16::/64`/`fd10:10::/64`) — обязательный prerequisite, на стенде
  **ни разу не применялся** — применить тоже.
- Стенд-критерий (из более раннего указания пользователя): **«Проверь конфигурации на
  стенде, используй CHR»** — всё проверять на живом стенде RouterOS CHR.
- Обязательные тесты глобального IPv6 из чек-листа §11: `ping -6 2001:4860:4860::8888`,
  `traceroute -6`, сплит-проверка по префиксам, RA-дистрибуция адресов хостам.

Ответы `ask_user` (в силе): `route_source=static`, `ipv6_prefixes=ula` (внутренний),
`split_policy=dual`.

Scope-дешжн: **fakebird остаётся IPv4-only** (BGP wire-протокол — вне скоупа, пользователь
прервал эту линию: «сосредоточься на конфигурационных файлах, а не на протоколе обмена
BGP сообщений»). Валидация v6-сплита на стенде — статические маршруты на R1 как
заменитель bird-маршрутов (согласованный компромисс).

---

## 2. Что уже сделано и проверено (сохраняется в git)

- **Аудит конфигурационных файлов** (гайд + скрипты) — весь текст приведён в соответствие
  с реальными параметрами RouterOS 7.21:
  - `afi=ip,ipv6` (НЕ `address-families`/`address-family`/`af`/`families`/`ipv6`);
  - `/routing/bgp/connection` — сингулярный префикс (`session` → no such prefix);
  - `.id` после ребута перечитывать; server-side `?`-запросы десинхронизируют API —
    полный print + фильтр в Python (в `ros_util.py`);
  - дренаж хвостового `!done` в API (trap-drain), баг `dynamic="false"` truthiness,
    `set_row`, `address-families` → `afi`, `set =instance=default`.
- **Валидация (до сброса):** `phase_ab.py` **34/34 exit 0**, `phase_r2.py` **17/17 exit 0**,
  все 5 скриптов компилируются (`PYTHONPYCACHEPREFIX=/tmp/pyc python3 -m py_compile …`).
- **PR #1 MERGED** → main `c4ec693` (2026-12-15T12:13:29Z). Гайд + все скрипты в main.
- Тяжёлые артефакты исключены `.gitignore` (`lab/images/`, `lab/tools/`, `lab/*.png`,
  `__pycache__/`, `*.pyc`).

Коммит рабочего состояния ведётся на ветке `arena/913616c3-arena-ipv6`
(`git push origin arena/913616c3-arena-ipv6`).

---

## 3. Сбросы песочницы — правило выживания

Было **два сброса** (12:16 и 13:06, оба — из git-состояния):

| Теряется каждый раз | Сохраняется |
|---|---|
| `lab/images/` (CHR qcow2), `lab/tools/` (qemu-musl), png | tracked-файлы гайда и `lab/*.py`, `.gitignore` |
| вся сеть стенда (taps/br-lan/veth/netns), процессы QEMU, QMP-сокеты | локальный `.git` с историей и веткой |
| `/etc/hosts` (записи github), `/tmp/*` | сами файлы репозитория |

**Вывод:** после каждого сброса — полный ребилд стенда (§5), а перед `git push`/`gh`
обязательно восстанавливать `/etc/hosts` (§4). Всё новое — коммитить сразу.

---

## 4. Окружение (проверено 2026-12-15 13:07)

- Debian 12, glibc **2.36**, 2 CPU (`nproc=2`), ~20G свободно, **нет `/dev/kvm`** → TCG.
- **DNS мёртв platform-wide** (UDP/TCP 53 таймаут к 8.8.8.8/1.1.1.1/шлюзу 169.254.0.22).
  TLS к сырым IP сбрасывается, **кроме разрешённых SNI**. Разрешены только хосты:
  `github.com`, `codeload.github.com`, `api.github.com`, `registry.npmjs.org`,
  `pypi.org`, `files.pythonhosted.org`.
- **Обход:** статические записи в `/etc/hosts` (проверены HTTP 200 ранее):
  ```
  140.82.112.3 github.com
  140.82.112.6 api.github.com
  140.82.112.9 codeload.github.com
  ```
  Добавлять: `sudo tee -a /etc/hosts` (права есть). Без них `git push`/`gh` падают.
- Инструменты: `gcc` 12.2 ✓, `make` ✓, `git` ✓, `python3`/`pip3` ✓, `npm` ✓,
  `gh` (авторизация ✓) ✓. **Нет:** `pkg-config`, dev-пакеты `glib-2.0`/`zlib`,
  `meson`, `ninja` → **исходная сборка QEMU заблокирована** (apt тоже заблокирован;
  pip `meson ninja` можно поставить, но без glib-dev всё равно не собрать).
- `gh`-особенности: `gh search code` не поддерживается (только commits/issues/prs/repos);
  `gh api search/*` → 404 (proxy); **`gh search repos "..."` работает**; contents API
  работает (`gh api repos/OWNER/REPO/contents/... --jq ...`).
- QMP/VNC требуют `sudo`; лаг скриншотов VNC 1–2 c; дамп памяти без KVM невозможен
  (`/dev/mem` запрещён) — конфигурация только через API/консоль (см. `lab/ros_util.py`,
  `lab/ros_console.py`).
- `/etc/hosts` после сброса (13:07) — только дефолтные записи, github-записей НЕТ.

---

## 5. Pipeline восстановления стенда (пошагово)

### 5.1 CHR-образ — ИСТОЧНИК НАЙДЕН (скачать заново, после сброса архив удалён)

- Репозиторий: **`samlabs-ca/mikrotikCHR-qcow`** — «qcow2 images from mikrotik chr»,
  ветка `main`, каталог `Stable-7.21/`, файл **`chr-7.21.qcow2` = 45 613 056 байт**
  (точно тот же образ, что был: `lab/images/chr/chr-7.21.qcow2`, ~43 МБ).
- Скачивание **только через разрешённый хост** (raw.githubusercontent.com заблокирован):
  ```bash
  mkdir -p lab/images/chr
  curl -sL --max-time 120 -o /tmp/chr-repo.tar.gz \
    "https://codeload.github.com/samlabs-ca/mikrotikCHR-qcow/tar.gz/refs/heads/main"
  tar xzf /tmp/chr-repo.tar.gz -C /tmp \
    mikrotikCHR-qcow-main/Stable-7.21/chr-7.21.qcow2 --strip-components=2 \
    --one-top-level=/home/user/arena-ipv6/lab/images/chr
  # либо проще: tar xzf … && cp /tmp/mikrotikCHR-qcow-main/Stable-7.21/chr-7.21.qcow2 lab/images/chr/
  ls -la lab/images/chr/chr-7.21.qcow2   # ожидается 45613056
  ```
  (Проверено в чате 12:27: архив 43 771 488 байт скачался успешно; после сброса 13:06 удалён.)
- Альтернатива: `gh api "repos/samlabs-ca/mikrotikCHR-qcow/contents/Stable-7.21/chr-7.21.qcow2"`
  с заголовком `Accept: application/vnd.github.raw`.

### 5.2 QEMU — предбинарник, НЕ сборка из исходников

- Исходная сборка заблокирована: нет `pkg-config`/glib-dev/zlib-dev, apt закрыт (§4).
- В прошлой жизни работал **`lab/tools/qemu-musl/package/bin/qemu-system-x86_64 -L …`**
  (QEMU 11.0.2, musl-сборка; npm-бинари под glibc требуют **GLIBC_2.38** — на 2.36 не идут;
  «musl works»). Сборка musl-тулчейна из `kraj/musl` тоже вариант, но C++ для QEMU
  нет — быстрее искать **готовый musl/static qemu-system-x86_64**.
- Следующий шаг: искать через `npm search`/`gh search repos` (registry.npmjs.org ✓),
  например пакеты типа «qemu static/musl/alpine»; кандидаты прошлого сеанса не
  зафиксированы — воспроизвести поиск: `npm search qemu system --json`,
  `gh search repos "qemu static binary"`, `gh search repos "qemu-system-x86_64 musl"`.
- Требуемый минимум функций: TCG-эмуляция x86_64, **VNC (:1/:2 — скриншоты!)**,
  QMP (sudo), virtio/ide-blk для qcow2, tap-сеть. Без `/dev/kvm` — обязательно `-accel tcg`.

### 5.3 Топология (команды, воспроизводимые один-в-один)

```bash
sudo ip link add br-lan type bridge
sudo ip addr add 172.16.0.10/24 dev br-lan && sudo ip link set br-lan up
sudo ip tuntap add dev tap-r1lan mode tap && sudo ip link set tap-r1lan master br-lan up
sudo ip tuntap add dev tap-r1wan mode tap
sudo ip addr add 11.11.11.11/24 dev tap-r1wan && sudo ip link set tap-r1wan up
sudo ip tuntap add dev tap-r2wan mode tap
sudo ip addr add 22.22.22.22/24 dev tap-r2wan && sudo ip link set tap-r2wan up
sudo ip link add veth-h type veth peer name veth-c
sudo ip addr add 100.64.0.1/30 dev veth-h && sudo ip link set veth-h up
sudo ip netns add internet
sudo ip link set veth-c netns internet
sudo ip netns exec internet ip addr add 100.64.0.2/30 dev veth-c
sudo ip netns exec internet ip link set veth-c up
sudo ip netns exec internet ip link set lo up
sudo ip netns exec internet ip addr add 192.0.2.1/32 dev lo
sudo ip netns exec internet ip addr add 198.51.100.1/32 dev lo
sudo ip netns exec internet ip addr add 8.8.8.8/32 dev lo
sudo ip netns exec internet ip addr add 1.1.1.1/32 dev lo
# policy routing хоста:
sudo ip rule add from all table 100 priority 100
sudo ip route add table 100 default via 172.16.0.1   # хост → в LAN через R1
# хостные маршруты к целям:
sudo ip route add 192.0.2.0/24 via 172.16.0.1
sudo ip route add 198.51.100.0/24 via 172.16.0.1
sudo ip route add 8.8.8.8/32 via 172.16.0.1
sudo ip route add 1.1.1.1/32 via 172.16.0.1
sudo sysctl -w net.ipv4.ip_forward=1
# (v6-дополнения — §7)
```
- DHCPv4 для LAN: `python3 lab/dhcpd.py` (на br-lan; R1 ether2 = клиент LAN).
- **Важно:** маршрут `8.8.8.8 via 172.16.0.1` перехватывает DNS-запросы хоста —
  после подъёма топологии github-записи `/etc/hosts` обязательны.

### 5.4 Запуск CHR и валидация v4

```bash
sudo lab/tools/qemu-musl/package/bin/qemu-system-x86_64 \
  -accel tcg -smp 2 -m 512 \
  -drive file=lab/images/chr/chr-7.21.qcow2,if=virtio,format=qcow2 \
  -netdev tap,id=wan1,ifname=tap-r1wan,script=no,downscript=no \
  -device virtio-net-pci,netdev=wan1 \
  -netdev tap,id=lan1,ifname=tap-r1lan,script=no,downscript=no \
  -device virtio-net-pci,netdev=lan1 \
  -qmp unix:/tmp/qmp-r1.sock,server,nowait -vnc :1 &   # R1
# R2: образ копируется (cp chr-7.21.qcow2 chr-r2.qcow2), wan=tap-r2wan,
#     лан-тап НЕ нужен (R2 в guide — без LAN), -vnc :2, qmp /tmp/qmp-r2.sock
```
- Ждать загрузки (логин admin без пароля, console timeout ~45 c — в `ros_console.py`).
- `sudo python3 lab/configure.py` → затем:
  - `sudo python3 lab/phase_ab.py` → ожидается **34/34, exit 0**;
  - `sudo python3 lab/phase_r2.py` → ожидается **17/17, exit 0**.
- fakebird: `fake-bgp-speaker-bird3-stand-in-1e8dbeb1` (перезапускать после сброса),
  слушает BGP на стенде; v4-only (§1).
- `python3 lab/tt.py` — traceroute-сессии (v4; `-6` ещё НЕ реализован — см. §7).

---

## 6. Стенд v4-состояние (эталон для сравнения, измерено до сброса)

- R1: 4 адреса / 4 маршрута / 15 дропов в фильтрах (last) / NAT masquerade out ether1.
  BGP Established; маршруты через 10.10.0.1 (wg) и 11.11.11.11 (ether1).
- R2: 2 адреса / 12 фильтров; публичный ключ `JAq7j9yQoRcGEcIXJoG+w5L6cfrSL+/w5MuaS4pKdjA=`
  (в `lab/pub_r2.txt`).
- Известная проблема (вне скоупа): R1 мог флапать BGP.

---

## 7. План IPv6: §10 (ULA) → §11 (глобальный)

### 7.1 §10 — внутренний ULA (команды из гайда, строки ~676–716; применить первым)

- R1: `/ipv6 settings set forward=yes`
- R1 bridge1: `address=fd16:16::1/64`, ND `ra=yes ns-stateful=yes ra-interval=1s
  ra-lifetime=none dnssl=none advertise-dns=no`
- R1: **отключить RA на всех остальных интерфейсах** (`/ipv6 nd set [find] interface=… disabled=yes`,
  кроме bridge1) — иначе хост получит RA от «не того» интерфейса.
- R1 wg1: `address=fd10:10::2/64`
- R2 wg1: `address=fd10:10::1/64` + маршрут `dst-address=fd16:16::/64 gateway=fd10:10::2`
- BGP: на обоих концах `afi=ip,ipv6`; экспортировать и ipv6-списки (firewall address-list
  обоих семейств).
- Тест §10 (после RA): `host2001:4860:4860::8888` и `traceroute -62001:4860:4860::8888`
  с хоста — 6 хопов, по RA-маршруту через R2/R3 (как в v4).
- **Ключевая нота §10:** `ra-lifetime=none` — временно; на этапе глобального IPv6
  сменить на **`ra-lifetime=30m`**.

### 7.2 §11 — глобальный IPv6 (заглушка в гайде, строки ~718–745; расширить)

План шагов из заглушки:
1. WAN-адреса (статика или SLAAC) на ether1 R1 и R2.
2. `::/0` defaults через шлюз провайдера на R1 и R2.
3. Делегированный префикс LAN на bridge1 + смена RA: `ra-lifetime=30m`.
4. Заметка о возвратном пути/асимметрии: провайдер знает LAN-префикс и должен принимать
   dst=LAN-prefix на ether1 R1 (на стенде — хост возвращает трафик к R1).
5. BIRD: `via_r2_v6`/`via_r1_v6` (маркеры `via fd16:16::1`/`blackhole`) + next-hop
   `to_r1_v6` — **для стенда: статические v6-маршруты на R1** (fakebird v4-only, §1).
6. Тесты: `ping -6 2001:4860:4860::8888`, `traceroute -6`, сплит по префиксам.

Чек-лист §11 (заполнить по факту): defaults на R1/R2; хосты получают global+default через
RA; v6-списки экспортированы; traceroute -6 подтверждает сплит.

### 7.3 Адресный план стенда (черновик, НЕ подтверждён пользователем — при расхождении
согласовать)

| Сегмент | Префикс | Адреса |
|---|---|---|
| WAN1 (R1 ether1 ↔ veth-h) | `2001:db8:11::/64` | host `::1`, R1 `::2` |
| WAN2 (R2 ether1 ↔ tap-r2wan) | `2001:db8:22::/64` | host `::1`, R2 `::2` |
| LAN (bridge1, RA) | `2001:db8:1::/64` | R1 `::1` |
| Ссылка host ↔ netns `internet` (veth-h/veth-c) | `2001:db8:ee::/64` | … |
| Цели в netns (на lo) | `2001:db8:ff::1` | общий target |
| Сплит-тесты (на lo netns) | `2001:db8:2::1` (через R2), `2001:db8:3::1` (через R1) | |

- Default провайдера: R1 → `2001:db8:11::1` (veth-h), R2 → `2001:db8:22::1` (tap-r2wan).
- **Хост:** маршруты `2001:db8:1::/64` (LAN) → R1-путь, `2001:db8:11::/64`, `2001:db8:22::/64`,
  `2001:db8:ee::/64` — прямые; **`net.ipv6.conf.br-lan.accept_ra=2`** (и на veth-h при
  необходимости): хост форвардит → по умолчанию `accept_ra=0` и RA не принимается.
- `lab/dhcpd.py` — только v4; v6-адреса хостам — RA (SLAAC/stateless), проверять
  `ip -6 addr show dev br-lan`.
- Реализация: отдельный `lab/phase_ipv6.py` (по образцу phase_ab/phase_r2: print → фильтр
  в Python), `tt.py` дополнить флагом `-6`.

### 7.4 Что править в гайде по итогу

- Расширить §11 (команды + заполненный чек-лист) — **сохраняя структуру `## N. Этап M`**
  и стиль (bash-блоки, numbered steps, «Проверка», чек-листы).
- Обновить строку 6 гайда: сейчас «глобальный IPv6 отложим до §11» — после выполнения
  этапа убрать/переформулировать отложку.
- Все вновь использованные факты/примеры — из External Sources (§10) или из стенда.

---

## 8. Инвентарь рабочего дерева (tracked, переживает сбросы)

- `internet-gateway-setup.md` — гайд (§10: ~676–716, §11-заглушка: ~718–745, отложка: стр. 6).
- `lab/ros_util.py`, `lab/ros_api.py` — API-клиент (trap-drain, `set_row`, фильтрация).
- `lab/phase_ab.py` (34 чека), `lab/phase_r2.py` (17 чеков) — валидация v4.
- `lab/configure.py` — сквозная конфигурация стенда.
- `lab/fakebird.py` — BGP-спикер (v4-only), `lab/fake_target.py` (superseded).
- `lab/tt.py` — traceroute-сессии (v4; нужен `-6`).
- `lab/ros_console.py` — консольный доступ (send-key), `lab/dhcpd.py` — DHCPv4-сервер.
- `lab/pub_r2.txt` — публичный ключ R2.
- `.gitignore` — `lab/images/`, `lab/tools/`, `lab/*.png`, `__pycache__/`, `*.pyc`.
- **Нет (после сброса, создать заново):** `lab/images/chr/chr-7.21.qcow2`,
  `lab/tools/qemu-musl/…`, `lab/phase_ipv6.py` (ещё не написан), png-скриншоты.

---

## 9. Известные тупики — НЕ повторять

- Официальный mikrotik.com / apt / raw.githubusercontent.com / docker hub — заблокированы SNI.
- Сборка QEMU из исходников на этом хосте — нет pkg-config/glib-dev (§4).
- npm qemu под glibc → GLIBC_2.38 > 2.36; только musl/static.
- `gh search code` / `gh api search/*` — не работают; `gh search repos` ✓.
- BIRD-исходники недоступны → fakebird (v4-only, вне скоупа wire-протокола).
- `librouteros` нет в PyPI → свой `ros_api.py`.
- Память процессов/дампы без KVM недоступны; конфигурация — только API/консоль.
- `py_compile` в корень → Permission denied на `__pycache__` → `PYTHONPYCACHEPREFIX=/tmp/pyc`.
- Console `?`-пробы не доходят (send-key) — работаем только через API.
- Все прошлые login-timeout были багами парсера `ros_util` — исправлено; при регрессе —
  читать `u.conn(host).cmd(...)` с полным print.

---

## 10. Порядок действий для нового чата (чек-лист)

1. [ ] `sudo tee -a /etc/hosts` — github-записи (§4).
2. [ ] Скачать CHR из `samlabs-ca/mikrotikCHR-qcow` → `lab/images/chr/chr-7.21.qcow2` (§5.1).
3. [ ] Найти/положить musl-или-static `qemu-system-x86_64` → `lab/tools/…` (§5.2).
4. [ ] Поднять топологию (§5.3) + `python3 lab/dhcpd.py`.
5. [ ] Запустить R1/R2 (§5.4), `configure.py`, `phase_ab` 34/34, `phase_r2` 17/17, fakebird.
6. [ ] Применить §10 (ULA) на стенде, прогнать RA-тесты хоста (§7.1).
7. [ ] Добавить глобальный v6: WAN addrs, `::/0`, делегированный префикс + `ra-lifetime=30m`,
   host-плумбинг (`accept_ra=2`, маршруты), статические v6-сплит-маршруты на R1 (§7.2–7.3).
8. [ ] Написать `lab/phase_ipv6.py` + `tt.py -6`; прогнать `ping -6`/`traceroute -6`,
   сплит-тесты `2001:db8:2::1`/`2001:db8:3::1`.
9. [ ] Расширить гайд §11 по факту стенда, убрать отложку в стр. 6 (§7.4).
10. [ ] Финальный чек-лист §11 + прогон всех скриптов; коммит → `git push origin
    arena/913616c3-arena-ipv6` → PR.

---

## 11. External Sources (ключевые)

- RFC 4271 §6.1 (error subcodes, malformed AS_PATH = 11) и §6.3 (first-AS enforcement) —
  для разбора BGP Notification (вне скоупа, но зафиксировано).
- MikroTik forum: Notification логируются как `Received Notification [code: (3,x), …]`,
  topics `route,bgp,error` — читать `/log` R1 при проблемах BGP.
- `samlabs-ca/mikrotikCHR-qcow` (github) — источник CHR-образов 7.21 (§5.1).
- Итоги `ask_user`: route_source=static, ipv6_prefixes=ula, split_policy=dual.
