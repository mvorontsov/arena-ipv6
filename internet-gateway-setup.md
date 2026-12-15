# Настойка интернет-шлюза с разделением трафика по автономным системам (AS)

**Состав:** MikroTik R1 (основной шлюз LAN) · MikroTik CHR R2 (второй выход) · Debian-хост с BIRD 3 в LAN
**Программное обеспечение:** RouterOS 7.x (с меню `/routing/bgp/connection`, т.е. ≥ 7.13), Debian 13 (trixie), BIRD 3
**Разделение:** два статических списка префиксов по AS → список «через R2», список «через R1», остальное — через R1 (default)
**Стек:** IPv4 работает полностью; IPv6 — внутренний ULA-каркас, глобальный IPv6 добавляется отдельным этапом (раздел 11)

---

## 1. Архитектура

### 1.1 Схема

```
                        LAN 172.16.0.0/24 (bridge1)
     ┌──────────────────────────────────────────────────────────┐
     │  хосты ──── 172.16.0.1 (R1, шлюз)   debian ─── 172.16.0.10 (bird3)
     └────────────────────────┬─────────────────────────────────┘
                              │
              ┌───────────────▼────────────────┐
              │  R1 (MikroTik)                 │
              │  bridge1 172.16.0.1/24         │
              │  wg1     10.10.0.2/24          │
              │  ether1  <R1_WAN_IP> → GW 11.11.11.11   ← выход №1 (провайдер 1)
              │  default 0.0.0.0/0 via 11.11.11.11
              └───────┬───────────────┬────────┘
                      │               │ BGP (TCP 179, LAN)
                      │               └──────────────► bird3 на Debian
                      │ WireGuard (UDP 51820)
              ┌───────▼────────────────┐
              │  R2 (MikroTik CHR)     │
              │  wg1 10.10.0.1/24      │
              │  ether1 <R2_WAN_IP> → GW 22.22.22.22  ← выход №2 (провайдер 2)
              │  default 0.0.0.0/0 via 22.22.22.22
              └────────────────────────┘

Поток «списка через R2»:  хост → R1 → wg-туннель → R2 → 22.22.22.22 → интернет
Поток «списка через R1»:  хост → R1 → 11.11.11.11 → интернет
Всё остальное (default):  хост → R1 → 11.11.11.11 → интернет
```

### 1.2 Таблица адресов и ASN

| Элемент | Значение |
|---|---|
| LAN (R1 bridge1) | `172.16.0.0/24`, шлюз `172.16.0.1` |
| WAN R1 (ether1) | `<R1_WAN_IP>/…`, шлюз `11.11.11.11` |
| WAN R2 (ether1) | `<R2_WAN_IP>/…` (публичный), шлюз `22.22.22.22` |
| WireGuard подсеть | `10.10.0.0/24`: R1 = `10.10.0.2`, R2 = `10.10.0.1` |
| WireGuard ULA (v6) | `fd10:10::/64`: R1 = `fd10:10::2`, R2 = `fd10:10::1` |
| LAN ULA (v6) | `fd16:16::/64`: R1 = `fd16:16::1`, Debian = `fd16:16::10` |
| Debian (bird3) | `172.16.0.10/24`, шлюз `172.16.0.1` |
| ASN R1 | `65001` (priv-ASN, можно заменить) |
| ASN R2 | `65002` |
| ASN Debian (bird3) | `65100` |
| Порты | WireGuard UDP `51820`, BGP TCP `179` |

### 1.3 Принцип работы

1. **R1 — шлюз по умолчанию для LAN**: default `0.0.0.0/0 → 11.11.11.11`.
2. **R2 — полностью независимый второй выход** в интернет; соединён с R1 только туннелем WireGuard, свой default `0.0.0.0/0 → 22.22.22.22`.
3. **BIRD 3 на Debian — «мозг»**: хранит два статических списка префиксов (собранные по AS-номерам) и по BGP раздаёт их на R1:
   - список «через R2» → маршруты с `next-hop = 10.10.0.1` (R1 кладёт их в wg-туннель);
   - список «через R1» → маршруты с `next-hop = 11.11.11.11` (явное закрепление прямого выхода).
4. **R1 устанавливает полученные маршруты** — они длиннее (специфичнее) default, поэтому трафик до них идёт по своему выходу, а остальной — по default через R1.
5. **NAT**: R1 маскарадит только то, что выходит в `ether1`; трафик в туннель не натится, а R2 маскарадит всё на свой `22.22.22.23` (`<R2_WAN_IP>`). Возвратный трафик идёт по conntrack через тот же выход.
6. **IPv6**: внутренний ULA-каркас (`fd16:16::/64`, `fd10:10::/64`), RA на LAN, BGP-сессия dual-stack — всё готово к включению глобального IPv6 без переделки.

### 1.4 Допущения и плейсхолдеры

> Исходные данные задают только шлюзы WAN. Остальное — принятые ниже допущения, подставьте свои значения.

| Плейсхолдер | Пример | Где взять |
|---|---|---|
| `<R1_WAN_IP>` | `11.11.11.12/24` | IP интерфейса ether1 R1 у провайдера 1 |
| `<R2_WAN_IP>` | `22.22.22.23` | Публичный IP ether1 R2 (нужен для endpoint WireGuard) |
| `<PUB_R1>`, `<PUB_R2>` | base64 | Публичные ключи WireGuard (см. этап 3) |
| Префиксы списков AS | — | Собраны на этапе 0 |

- IP bridge1 R1 = `172.16.0.1/24` (шлюз LAN), Debian = `172.16.0.10/24` — если у вас другие адреса, замените во всех конфигах.
- Если IP интерфейса и шлюз у вас совпадают в одной подсети иначе (например, /32 + on-link gateway) — адаптируйте `gateway=` и `bgp_next_hop` соответственно.
- RouterOS старее 7.13: команда BGP называется `/routing/bgp/session add` (параметры `local.address`, `local.as`, `remote.address`, `remote.as`, `address-families`, `ebgp-multihop`) — сути не меняет.

---

## 2. Этап 0 — Подготовка данных

### 2.1 Сбор префиксов для списков по AS

```bash
# Вариант 1 — RIPEstat (реально объявляемые префиксы AS):
curl -s 'https://stat.ripe.net/data/network-info/data.json?resource=AS15169' | jq -r '.data.prefixes[]'

# Вариант 2 — whois по origin-AS (IRR route-objects):
whois -h whois.ripe.net -- '-i origin AS15169' | grep -E '^(route|route6):'
```

Правила сбора:

- берите **только точные префиксы, которые объявляет сам AS** (origin), не его сверхсетки;
- IRR-объекты бывают устаревшими — сверяйте с RIPEstat/RIS;
- у больших AS (сотни префиксов) либо берите основные, либо планируйте переход на полные таблицы с фильтром по AS-path (раздел 12.4);
- результат разбейте на два списка: **«через R2»** и **«через R1»**.

### 2.2 Чек-лист этапа

- [ ] Получен IP интерфейса `<R1_WAN_IP>` у провайдера 1
- [ ] Получен публичный IP `<R2_WAN_IP>` (endpoint для WireGuard)
- [ ] Выбраны ASN: `65001` (R1), `65002` (R2), `65100` (Debian) — или свои
- [ ] Собраны префиксы списка «через R2»
- [ ] Собраны префиксы списка «через R1»
- [ ] Доступ к R1 (WinBox/SSH), R2 (SSH/WinBox), Debian (SSH)
- [ ] Версия RouterOS ≥ 7.13 (есть `/routing/bgp/connection`); Debian 13 (в репозитории `bird3`)

---

## 3. Этап 1 — R1: базовая конфигурация (LAN, WAN, NAT, firewall)

Выполняется на R1. Если на роутере дефолтная конфигурация RouterOS — учтите примечания.

### 3.1 Адреса и маршрут по умолчанию

```
/ip address add address=<R1_WAN_IP> interface=ether1 comment="WAN от провайдера 1"
/ip address add address=172.16.0.1/24 interface=bridge1 comment="LAN"
/ip route add dst-address=0.0.0.0/0 gateway=11.11.11.11 comment="default через провайдера 1"
```

> Если ether1 настроен как DHCP-клиент провайдера — уберите его: `/ip dhcp-client remove [find interface=ether1]`.
> **Внимание:** удаление dhcp-client снимает адрес и default-маршрут — выполняйте это из LAN/консоли,
> а не по сессии, привязанной к WAN-адресу (в лаборатории адрес DHCP совпадает со статическим,
> поэтому состояние «до» и «после» одинаково).
> Если на bridge1 остался старый адрес (например, 192.168.88.1) — удалите его или оставьте дополнительно.

### 3.2 NAT (маскарад) — только в WAN

```
/ip firewall nat add chain=srcnat out-interface=ether1 action=masquerade comment="NAT только в WAN"
```

> Важно: правило должно действовать **только** на `ether1`. Трафик, уходящий в `wg1` (через R2), не натим — его замаскарадит R2. Если у вас уже есть masquerade с `out-interface-list=WAN`, убедитесь, что `wg1` не входит в этот список.

### 3.3 Межсетевой экран (минимальный набор)

```
/ip firewall filter add chain=input action=accept connection-state=established,related comment="in: established"
/ip firewall filter add chain=input action=drop connection-state=invalid comment="in: invalid"
/ip firewall filter add chain=input action=accept in-interface=bridge1 comment="in: доверяем LAN"
/ip firewall filter add chain=input action=accept protocol=udp dst-port=51820 comment="in: WireGuard"
/ip firewall filter add chain=input action=accept protocol=tcp dst-port=179 src-address=172.16.0.0/24 comment="in: BGP от bird3"
/ip firewall filter add chain=input action=accept protocol=icmp comment="in: ICMP v4"
/ip firewall filter add chain=input action=accept protocol=icmpv6 comment="in: ICMPv6 (нужен для IPv6, этап 8)"
/ip firewall filter add chain=input action=drop comment="in: drop остального"
/ip firewall filter add chain=forward action=accept connection-state=established,related comment="fwd: established"
/ip firewall filter add chain=forward action=drop connection-state=invalid comment="fwd: invalid"
/ip firewall filter add chain=forward action=accept in-interface=bridge1 out-interface=ether1 comment="fwd: LAN → WAN"
/ip firewall filter add chain=forward action=accept in-interface=bridge1 out-interface=wg1 comment="fwd: LAN → туннель к R2"
/ip firewall filter add chain=forward action=accept in-interface=wg1 out-interface=bridge1 comment="fwd: туннель → LAN"
/ip firewall filter add chain=forward action=accept in-interface=wg1 out-interface=ether1 comment="fwd: туннель → WAN (возврат)"
/ip firewall filter add chain=forward action=drop comment="fwd: drop остального"
```

> **Порядок добавления (важно):** сначала добавьте **forward**-правила, а `chain=input ... action=drop`
> (`in: drop остального`) — **последним**. Пока его нет, вы сохраняете доступ к API/Winbox; после
> добавления новые API-подключения с WAN закрываются (работают уже открытые сессии и доступ из LAN).
> Настройку удобнее вести по LAN-сессии (`172.16.0.1`) или с консоли/VNC.

> **После применения проверьте порядок:** `/ip firewall filter print` — `in: drop остального` должен быть
> последним в `chain=input`, `fwd: drop остального` — последним в `chain=forward`. При доработке уже
> существующего firewall новые правила добавляются **в конец** цепочки: если там уже стоит старый drop,
> вставленные перед ним accept-правила работать не будут (проверено на стенде) — в этом случае удалите
> поздний drop и добавьте его заново последним.

> Если у вас уже работает конфигурация firewall — не переписывайте её, а убедитесь, что разрешены: UDP 51820 на input, TCP 179 из `172.16.0.0/24`, ICMP/ICMPv6 и пересылка в обе стороны между `bridge1`, `wg1`, `ether1`.

### 3.4 MSS-clamp для туннеля (рекомендуется)

Без этого большие TCP-сессии через WireGuard могут вставать из-за PMTU:

```
/ip firewall mangle add chain=forward protocol=tcp tcp-flags=syn action=change-mss new-mss=1360 out-interface=wg1 passthrough=yes comment="MSS → туннель"
/ip firewall mangle add chain=forward protocol=tcp tcp-flags=syn action=change-mss new-mss=1360 in-interface=wg1 passthrough=yes comment="MSS ← туннель"
```

### 3.5 DHCP для LAN (опционально)

```
/ip pool add name=lan-pool ranges=172.16.0.100-172.16.0.200
/ip dhcp-server add name=lan interface=bridge1 address-pool=lan-pool lease-time=10m
/ip dhcp-server network add address=172.16.0.0/24 gateway=172.16.0.1 dns-server=172.16.0.1
```

(Debian в инструкции — на статическом адресе `172.16.0.10`, вне пула.)

### 3.6 Чек-лист этапа

- [ ] `ether1` имеет `<R1_WAN_IP>`, `bridge1` — `172.16.0.1/24`
- [ ] `/ip route print` → default `0.0.0.0/0 via 11.11.11.11`
- [ ] Masquerade действует только на `ether1` (wg1 не затронут)
- [ ] Разрешены UDP 51820, TCP 179 из LAN, ICMP/ICMPv6, пересылка bridge1↔wg1↔ether1
- [ ] Хост LAN пингует `172.16.0.1` и выход в интернет (`ping 8.8.8.8`)

---

## 4. Этап 2 — R2 (CHR): второй выход

Выполняется на CHR R2.

### 4.1 WAN, default, маршрут до LAN

```
/ip dhcp-client remove [find] comment="CHR по умолчанию может иметь DHCP-клиент"
/ip address add address=<R2_WAN_IP> interface=ether1 comment="WAN от провайдера 2"
/ip route add dst-address=0.0.0.0/0 gateway=22.22.22.22 comment="default через провайдера 2"
/ip route add dst-address=172.16.0.0/24 gateway=10.10.0.2 comment="LAN R1 через туннель"
```

> Маршрут до `172.16.0.0/24` через `10.10.0.2` обязателен: без него R2 не сможет отвечать хостам LAN и не сможет работать BGP-сессия к bird3.

### 4.2 NAT (маскарад в свой WAN)

```
/ip firewall nat add chain=srcnat out-interface=ether1 action=masquerade comment="NAT всего в выход провайдера 2"
```

### 4.3 Firewall (CHR по умолчанию без фильтров — защитите management)

```
/ip firewall filter add chain=input action=accept connection-state=established,related comment="in: established"
/ip firewall filter add chain=input action=drop connection-state=invalid comment="in: invalid"
/ip firewall filter add chain=input action=accept protocol=udp dst-port=51820 comment="in: WireGuard"
/ip firewall filter add chain=input action=accept protocol=icmp comment="in: ICMP v4"
/ip firewall filter add chain=input action=accept protocol=icmpv6 comment="in: ICMPv6"
/ip firewall filter add chain=input action=accept in-interface=wg1 comment="in: из туннеля (LAN R1, bird3)"
/ip firewall filter add chain=input action=drop comment="in: drop остального"
/ip firewall filter add chain=forward action=accept connection-state=established,related comment="fwd: established"
/ip firewall filter add chain=forward action=drop connection-state=invalid comment="fwd: invalid"
/ip firewall filter add chain=forward action=accept in-interface=wg1 out-interface=ether1 comment="fwd: туннель → WAN"
/ip firewall filter add chain=forward action=accept in-interface=ether1 out-interface=wg1 comment="fwd: WAN → туннель (возврат)"
/ip firewall filter add chain=forward action=drop comment="fwd: drop остального"
```

> **Порядок добавления:** аналогично R1 — `chain=input ... action=drop` добавляйте **последним**
> (иначе заблокируете новые подключения к API). На R2 нет LAN-интерфейса, поэтому после применения
> input-drop новые API-сессии с WAN невозможны: работайте по уже открытой сессии либо через туннель
> (с хоста LAN: маршрут до `10.10.0.1` через `172.16.0.1`).

Убедитесь, что пересылка включена: `/ip settings print` → `ip-forward=yes` (на CHR включено по умолчанию).

### 4.4 Чек-лист этапа

- [ ] `ether1` имеет `<R2_WAN_IP>`, default через `22.22.22.22`
- [ ] Есть маршрут `172.16.0.0/24 via 10.10.0.2`
- [ ] Masquerade на `ether1`
- [ ] Разрешены UDP 51820, ICMP/ICMPv6, пересылка wg1↔ether1
- [ ] С R2 пингуется его шлюз `22.22.22.22`

---

## 5. Этап 3 — Туннель WireGuard R1 ↔ R2

Ключи генерируются на роутерах автоматически при создании интерфейса.

### 5.1 R1

```
/interface wireguard add name=wg1 listen-port=51820 comment="туннель к R2"
/ip address add address=10.10.0.2/24 interface=wg1
/interface wireguard print detail where name=wg1
```

Из вывода скопируйте `public-key` роутера R1 — это `<PUB_R1>` (нужен R2).

```
/interface wireguard peers add interface=wg1 public-key="<PUB_R2>" endpoint-address=<R2_WAN_IP> endpoint-port=51820 allowed-address=0.0.0.0/0,::/0 comment="R2"
```

> В RouterOS 7.x нет параметра `endpoint=` — endpoint задаётся двумя параметрами `endpoint-address=` и `endpoint-port=` (проверено на 7.21: `endpoint=` отклоняется).

> `allowed-address=0.0.0.0/0,::/0` — туннель транзитный: через него идут пакеты с произвольными исходными адресами (возвратный трафик), фильтровать по источникам нельзя; аутентификация — по ключам.

### 5.2 R2

```
/interface wireguard add name=wg1 listen-port=51820 comment="туннель к R1"
/ip address add address=10.10.0.1/24 interface=wg1
/interface wireguard print detail where name=wg1
```

Скопируйте `public-key` R2 — это `<PUB_R2>`.

```
/interface wireguard peers add interface=wg1 public-key="<PUB_R1>" allowed-address=0.0.0.0/0,::/0 comment="R1"
```

Если у R1 статический публичный IP — добавьте endpoint (иначе оставьте без него, R1 сам инициирует):

```
/interface wireguard peers set [find comment="R1"] endpoint-address=<R1_WAN_IP> endpoint-port=51820
```

### 5.3 Проверка туннеля

На R1:

```
/interface wireguard peers print          # у пира R2: active=yes, last-handshake < недавно
/ping10.10.0.1 count=3
```

На R2:

```
/ping10.10.0.2 count=3
/ping172.16.0.1 count=3                  # шлюз LAN через туннель
```

### 5.4 Чек-лист этапа

- [ ] На обоих роутерах создан `wg1` с адресами `10.10.0.2` (R1) и `10.10.0.1` (R2)
- [ ] Пиры добавлены, `allowed-address=0.0.0.0/0,::/0`
- [ ] `active=yes` / `last-handshake` обновляется
- [ ] R1 пингует `10.10.0.1`, R2 — `10.10.0.2` и `172.16.0.1`

---

## 6. Этап 4 — Debian: адресация и установка BIRD 3

### 6.1 Сетевой интерфейс

Пример для ifupdown (`/etc/network/interfaces` или `/etc/network/interfaces.d/eth0`); для netplan — эквивалент в `/etc/netplan/*.yaml`:

```
auto eth0
iface eth0 inet static
    address 172.16.0.10/24
    gateway 172.16.0.1
    dns-nameservers 1.1.1.1 8.8.8.8
```

Маршрут до туннельной подсети не нужен — он идёт через default (`172.16.0.1`), у R1 `10.10.0.0/24` связан с `wg1`.

Применить: `sudo systemctl restart networking` (или `netplan apply`).

### 6.2 Установка bird3

```bash
sudo apt update
sudo apt install -y bird3 jq        # jq — для примеров со сбором префиксов
sudo systemctl enable --now bird
```

> **Debian 12 (bookworm):** пакета `bird3` в репозитории нет — поставьте `bird2` (`sudo apt install bird2`, конфигурация совместима) либо репозиторий CZ.NIC: https://pkg.labs.nic.cz (секция `bird3`).
> **Debian 13 (trixie):** `bird3` 3.1.0 уже в main. Бинарники демона — `bird`/`birdc`, сервис — `bird.service`, конфиг — `/etc/bird/bird.conf`.

### 6.3 Чек-лист этапа

- [ ] Debian имеет `172.16.0.10/24`, шлюз `172.16.0.1`, пингует `8.8.8.8` и `10.10.0.1`
- [ ] `systemctl status bird` — active (running)
- [ ] `bird -p -c /etc/bird/bird.conf` — без вывода, код 0 (конфиг есть/пустой корректный)

---

## 7. Этап 5 — BIRD 3: списки AS и фильтры

Полный конфиг `/etc/bird/bird.conf` для IPv4-этапа:

```
# /etc/bird/bird.conf — BIRD 3, хост 172.16.0.10 в LAN R1
router id 172.16.0.10;
log syslog all;

protocol device { }

# Ядро Debian учитываем только для чтения: birdу нужен маршрут до 172.16.0.0/24,
# чтобы разрешать шлюз статических маршрутов. В ядро ничего не экспортируем —
# шлюзом для хостов LAN остаётся R1.
protocol kernel {
  ipv4 { import all; export none; };
  ipv6 { import all; export none; };
}

# ==============================================================
# СПИСОК 1 — AS, трафик к которым идёт ЧЕРЕЗ R2 (в туннель).
# Маркер списка: шлюз 172.16.0.1 (R1).
# Каждый префикс — отдельная строка "route ... via 172.16.0.1;".
# ==============================================================
protocol static via_r2 {
  ipv4;
  # --- ЗАМЕНИТЕ на префиксы вашего списка «через R2»: ---
  route 192.0.2.0/24 via 172.16.0.1;
  # route 203.0.113.0/24 via 172.16.0.1;
}

# ==============================================================
# СПИСОК 2 — AS, трафик к которым закреплён ЗА R1 (прямой выход).
# Маркер списка: маршрут blackhole.
# ВАЖНО: в этом протоколе ТОЛЬКО blackhole, без "via" —
# иначе фильтр отнесёт префикс к списку 1.
# ==============================================================
protocol static via_r1 {
  ipv4;
  # --- ЗАМЕНИТЕ на префиксы вашего списка «через R1»: ---
  route 198.51.100.0/24 blackhole;
  # route 192.0.216.0/24 blackhole;
}

# Экспорт в R1: превращаем статику в BGP-маршруты с нужным next-hop.
# ВАЖНО: без явного bgp_next_hop R1 получил бы next-hop самого Debian
# (172.16.0.10) и отправлял бы трафик в никуда — разделение бы не работало.
filter export_to_r1 {
  # Список 1 «через R2» → next-hop = адрес R2 в туннеле
  if (source = RTS_STATIC && gw = 172.16.0.1) then {
    bgp_next_hop = 10.10.0.1;
    accept;
  }
  # Список 2 «через R1» → next-hop = WAN-шлюз R1 (прямой выход)
  if (source = RTS_STATIC && dest = RTD_BLACKHOLE) then {
    bgp_next_hop = 11.11.11.11;
    accept;
  }
  # Всё остальное (ядро, маршруты от пиров) — наружу не отдаём
  reject;
}

# Сессия с R1 — сюда уходят политические маршруты
protocol bgp to_r1 {
  description "R1 - основной шлюз LAN";
  local 172.16.0.10 as 65100;
  neighbor 172.16.0.1 as 65001;
  ipv4 {
    import all;
    export filter export_to_r1;
  };
}

# Сессия с R2 — мониторинг доступности второго выхода (опционально, но полезно)
protocol bgp to_r2 {
  description "R2 - второй выход (мониторинг)";
  local 172.16.0.10 as 65100;
  neighbor 10.10.0.1 as 65002;
  multihop 3;
  ipv4 {
    import all;
    export none;
  };
}
```

Применение и проверка:

```bash
sudo bird -p -c /etc/bird/bird.conf     # синтаксис: должно быть пусто, код 0
sudo birdc configure                     # применить без перезапуска (сессии не рвутся)
sudo birdc show status
sudo birdc show protocols                # to_r1 / to_r2 — пока Connect/Active, до этапа 6
```

### Чек-лист этапа

- [ ] `bird -p` проходит без ошибок
- [ ] `birdc configure` — без ошибок
- [ ] В `via_r2` лежат все префиксы списка «через R2» с `via 172.16.0.1`
- [ ] В `via_r1` лежат все префиксы списка «через R1» с `blackhole`
- [ ] В фильтре `export_to_r1` — два `bgp_next_hop`: `10.10.0.1` и `11.11.11.11`
- [ ] `birdc show route export to_r1` показывает ровно префиксы обоих списков

---

## 8. Этап 6 — BGP-сессии R1/R2 ↔ bird3

### 8.1 R1 — сессия с bird3

Сначала **instance** (без `as` instance неработоспособен), затем connection:

```
/routing/bgp/instance print
# default уже есть — НЕ добавляйте второй, установите as/router-id:
/routing/bgp/instance set [find name=default] as=65001 router-id=172.16.0.1
# instance ещё нет (router-id можно не указывать — RouterOS возьмёт его
# из local.address первого connection; проверено на 7.21):
/routing/bgp/instance add name=default as=65001
/routing/bgp/connection add name=to-bird instance=default local.address=172.16.0.1 local.role=ebgp as=65001 remote.address=172.16.0.10 remote.as=65100 connect=yes listen=yes
```

> **Проверено на RouterOS 7.21:** параметры `address-families` и `router-id` в `connection add` отклоняются
> («unknown parameter») — router-id берётся из instance, адресное семейство задаётся параметром `afi` (§10.5).
> Порядок «instance до connection» обязателен: если добавить connection без готового instance, RouterOS может
> создать `default` сам (без `as`), а повторный `instance add name=default ...` создаст **дубликат** с тем же
> именем — RouterOS дубликаты не запрещает, привязка connection к ним неочевидна, и при удалении «лишнего»
> instance connection остаётся без привязки. Всегда: `instance print` → `set`-или-`add` с `as` → `connection add`.

Проверка:

```
/routing/bgp/session print
```

Ожидаем флаг `E` (Established) у сессии `to-bird`.

> Если у вас ранний ROS7 без `/routing/bgp/connection`:
> `/routing/bgp/session add name=to-bird local.address=172.16.0.1 local.as=65001 remote.address=172.16.0.10 remote.as=65100 address-families=ip`

### 8.2 R2 — сессия с bird3 (опционально, мониторинг)

Аналогично §8.1 — сначала instance, затем connection:

```
/routing/bgp/instance print
# default уже есть:
/routing/bgp/instance set [find name=default] as=65002 router-id=10.10.0.1
# instance ещё нет:
/routing/bgp/instance add name=default as=65002
/routing/bgp/connection add name=to-bird instance=default local.address=10.10.0.1 local.role=ebgp as=65002 remote.address=172.16.0.10 remote.as=65100 multihop=yes connect=yes listen=yes
```

`multihop=yes` обязателен: между R2 и Debian два маршрутизатора (R1 и туннель).

### 8.3 Проверка с обеих сторон

На Debian:

```bash
sudo birdc show protocols
# to_r1   BGP      up    Established  ... 172.16.0.1   65001
# to_r2   BGP      up    Established  ... 10.10.0.1    65002
sudo birdc show route export to_r1      # что реально отправляем в R1
```

На R1:

```
/routing/bgp/session print              # флаг E
/ip route print where dst-address=192.0.2.0/24     # gateway=10.10.0.1 (пример списка R2)
/ip route print where dst-address=198.51.100.0/24  # gateway=11.11.11.11 (пример списка R1)
```

### Чек-лист этапа

- [ ] На R1 сессия `to-bird` — Established
- [ ] На R2 сессия `to-bird` — Established (если настраивали)
- [ ] В bird обе сессии Established, ошибок в `journalctl -u bird` нет
- [ ] `birdc show route export to_r1` = ровно списки из этапа 5
- [ ] На R1 появились маршруты префиксов списков: `gateway=10.10.0.1` и `gateway=11.11.11.11`, `scope=10`

---

## 9. Этап 7 — Приёмка IPv4: проверка разделения трафика

Для наглядности в примерах используются TEST-NET-адреса из списков этапа 5 (`192.0.2.0/24` — «через R2», `198.51.100.0/24` — «через R1»). Подставьте реальные префиксы своих списков.

### 9.1 Тесты с хоста LAN (172.16.0.x)

```bash
traceroute -n 192.0.2.1        # ожидаем: 172.16.0.1 → 10.10.0.1 → 22.22.22.22 → ...
traceroute -n 198.51.100.1     # ожидаем: 172.16.0.1 → 11.11.11.11 → ...
ping -c3 8.8.8.8               # общий выход работает (через R1)
```

### 9.2 Тесты на роутерах и хосте

На R1:

```
/ip route print where dst-address=192.0.2.0/24     # активный маршрут, gateway=10.10.0.1
/tool fetch url="http://ip-api.com/line?fields=query" mode=http
```

На R2 (виден ли транзитный трафик):

```
/tool sniffer quick interface=wg1 ip-address=192.0.2.1
```

На Debian:

```bash
sudo birdc show route export to_r1
sudo birdc show route for 192.0.2.0/24             # next-hop (bgp_next_hop) = 10.10.0.1
```

### 9.3 Чек-лист приёмки IPv4

- [ ] Обе BGP-сессии Established (bird + R1 + R2)
- [ ] `export to_r1` содержит только префиксы списков (ничего лишнего)
- [ ] Маршруты списка «через R2» на R1: `gateway=10.10.0.1`, активны
- [ ] Маршруты списка «через R1» на R1: `gateway=11.11.11.11`, активны
- [ ] `traceroute` до префикса списка «через R2» идёт через `10.10.0.1` и далее через `22.22.22.22`
- [ ] `traceroute` до префикса списка «через R1» идёт через `11.11.11.11`
- [ ] Трафик вне обоих списков идёт через R1 (default) — `traceroute` до `8.8.8.8` показывает `11.11.11.11` вторым хопом
- [ ] Интернет работает с хостов LAN, Debian, с R1 и с R2
- [ ] Возвратный трафик работает (загрузка данных через оба выхода, не только ping)

---

## 10. Этап 8 — IPv6: внутренний ULA-каркас

Цель этапа: полноценный IPv6 внутри — адреса на всех интерфейсах, RA на LAN, IPv6 поверх туннеля, dual-stack BGP. Глобальный (публичный) IPv6-интернет — отдельный этап 11.

### 10.1 R1

```
/ipv6 settings set forward=yes
/ipv6 address add address=fd16:16::1/64 interface=bridge1 advertise=yes comment="LAN ULA"
/ipv6 address add address=fd10:10::2/64 interface=wg1 advertise=no comment="WG ULA"
/ipv6 nd add interface=bridge1 ra-interval=30s-100s ra-lifetime=none managed-address-configuration=no other-configuration=no advertise-dns=no comment="RA: только префикс, без шлюза по умолчанию"
```

Если в `/ipv6 nd print` есть запись для `interface=all` (шлёт RA на WAN тоже) — отключите её:

```
/ipv6 nd set [find interface=all] disabled=yes
```

> `ra-lifetime=none` — пока в сети нет глобального IPv6, не навязываем хостам default-маршрут (он некуда вёл бы). Когда появится глобальный IPv6 — этап 11.

Проверка: `/ipv6 address print`, `/ipv6 nd print`, с хоста LAN — `ip -6 addr` показывает `fd16:16::…` (SLAAC), `ip -6 route` — маршрут по умолчанию отсутствует, `fd16:16::/64` on-link.

### 10.2 R2

```
/ipv6 settings set forward=yes
/ipv6 address add address=fd10:10::1/64 interface=wg1 advertise=no comment="WG ULA"
/ipv6 route add dst-address=fd16:16::/64 gateway=fd10:10::2 comment="LAN R1 по IPv6 через туннель"
```

### 10.3 Debian

Добавить IPv6-адрес к интерфейсу (ifupdown):

```
iface eth0 inet6 static
    address fd16:16::10/64
```

(в netplan — `addresses: [fd16:16::10/64]`), затем `sudo systemctl restart networking` или `netplan apply`.

Проверка: `ping -6 fd16:16::1`, `ping -6 fd10:10::1` (до R2 — через R1).

### 10.4 BIRD 3: IPv6-канал и списки

Добавить в `/etc/bird/bird.conf`:

```
# --- в протокол kernel уже добавлен ipv6-канал (этап 5) ---

# Список 1 v6 «через R2» (заполняется при глобальном IPv6, этап 11)
protocol static via_r2_v6 {
  ipv6;
  # route <префикс> via fd16:16::1;
}

# Список 2 v6 «через R1» (маркер — blackhole, как в IPv4)
protocol static via_r1_v6 {
  ipv6;
  # route <префикс> blackhole;
}

filter export_to_r1_v6 {
  if (source = RTS_STATIC && gw = fd16:16::1) then {
    bgp_next_hop = fd10:10::1;          # R2 в туннеле
    accept;
  }
  if (source = RTS_STATIC && dest = RTD_BLACKHOLE) then {
    # На этапе 11 замените на реальный IPv6-шлюз R1 (WAN-шлюз провайдера),
    # например: bgp_next_hop = 2001:db8:11::1;
    bgp_next_hop = 2001:db8:11::1;
    accept;
  }
  reject;
}
```

И в протокол `to_r1` добавить ipv6-канал:

```
protocol bgp to_r1 {
  description "R1 - основной шлюз LAN";
  local 172.16.0.10 as 65100;
  neighbor 172.16.0.1 as 65001;
  ipv4 {
    import all;
    export filter export_to_r1;
  };
  ipv6 {
    import all;
    export filter export_to_r1_v6;
  };
}
```

(в `to_r2` при желании — `ipv6 { import all; export none; };`)

Применить: `sudo bird -p && sudo birdc configure`.

### 10.5 R1: включить IPv6 в BGP-сессии

```
/routing/bgp/connection set [find name=to-bird] afi=ip,ipv6
```

> **Проверено на RouterOS 7.21:** параметр называется именно `afi` — `address-families` (и `address-family`)
> отклоняются как «unknown parameter» (в т.ч. в `set`). Значение `ip,ipv6` принимается; после установки
> `/routing/bgp/connection print` показывает `afi: ip,ipv6`.

Проверка: `/routing/bgp/session print` — сессия Established, в `detail` у сессии должен быть `eor=ip,ipv6` (обмен завершён по обоим семействам); на Debian `birdc show protocols all to_r1` — ipv6-канал Established.

### 10.6 Чек-лист IPv6-этапа

- [ ] R1: `fd16:16::1/64` на bridge1, `fd10:10::2/64` на wg1, `forward=yes`
- [ ] R2: `fd10:10::1/64` на wg1, маршрут `fd16:16::/64 via fd10:10::2`, `forward=yes`
- [ ] Debian: `fd16:16::10/64`, пингует `fd16:16::1` и `fd10:10::1`
- [ ] Хосты LAN получают ULA по SLAAC, default-маршрута IPv6 пока нет (так и задумано)
- [ ] ICMPv6 разрешён на R1 и R2 (input)
- [ ] BGP dual-stack: `afi=ip,ipv6`, оба канала Established
- [ ] `bird -p` проходит, `birdc configure` без ошибок, экспорт `to_r1` по v6 пуст (списки пока не заполнены)

---

## 11. Этап 9 — Глобальный IPv6 (отдельный этап, когда появятся префиксы)

Планируется, когда провайдеры выделят глобальные префиксы (R1 и/или R2). Порядок работ:

1. **Адреса WAN**: глобальный префикс на `ether1` R1 и/или R2 (статика или SLAAC от провайдера).
2. **Default IPv6 на R1**: `/ipv6 route add dst-address=::/0 gateway=<шлюз-провайдера-1>` — и на R2 аналогично для выхода №2.
3. **LAN-префикс**: делегированный /64 (или /56) на `bridge1` R1 вместо/в дополнение к ULA, RA: `ra-lifetime=30m` (хосты получают default-шлюз `fd16:16::1` → далее префикс LAN), префикс в `/ipv6 address` с `advertise=yes`.
4. **Возвратный трафик**: трафик «через R2» выходит префиксом LAN; возврат придёт на R1 напрямую (маршрут префикса LAN знает провайдер R1) — асимметрия, но для stateless IPv6 это работает; убедитесь, что R1 принимает на `ether1` пакеты с dst = префикс LAN.
5. **BIRD**: заполнить `via_r2_v6` / `via_r1_v6` реальными префиксами (маркеры те же: `via fd16:16::1` и `blackhole`), в `to_r1_v6` подставить в `bgp_next_hop` второй ветки реальный IPv6-шлюз R1 (или убрать ветку, если список «через R1» по v6 не нужен).
6. **Тесты**: `ping -6 2001:4860:4860::8888`, `traceroute -6` до префикса из списка — через `fd10:10::1`, до остальных — через шлюз провайдера R1.

Чек-лист:

- [ ] Default IPv6 есть на R1 (и на R2 — для второго выхода)
- [ ] Хосты LAN получают global + default по RA
- [ ] Списки v6 в bird заполнены, `export to_r1` по v6 содержит нужные префиксы
- [ ] `traceroute -6` подтверждает разделение по обоим выходам

---

## 12. Эксплуатация

### 12.1 Как добавить AS в список

1. Собрать префиксы AS (команды этапа 0).
2. Решить выход: «через R2» или «через R1».
3. Отредактировать `/etc/bird/bird.conf`:
   - выход через R2 → добавить строку `route <префикс> via 172.16.0.1;` в протокол `via_r2`;
   - выход через R1 → добавить строку `route <префикс> blackhole;` в протокол `via_r1`.
4. `sudo bird -p -c /etc/bird/bird.conf && sudo birdc configure`
5. Проверить:
   ```bash
   sudo birdc show route export to_r1          # префикс появился в экспорте
   ```
   на R1: `/ip route print where dst-address=<префикс>` — нужный gateway, статус активен.
6. Тест: `traceroute -n <тестовый-адрес-из-префикса>` — второй хоп `10.10.0.1` или `11.11.11.11`.

Чек-лист:

- [ ] Префикс добавлен в правильный протокол (`via_r2` с `via`, `via_r1` с `blackhole`)
- [ ] `bird -p` и `birdc configure` без ошибок
- [ ] Маршрут появился на R1 с нужным gateway и активен
- [ ] Трассировка подтверждает выход

### 12.2 Мониторинг

| Что | Команда |
|---|---|
| Состояние BGP в bird | `birdc show protocols` / `birdc show protocols all to_r1` |
| Что отправляем в R1 | `birdc show route export to_r1` |
| Журнал bird | `journalctl -u bird -f` |
| Сессии на R1/R2 | `/routing/bgp/session print` |
| Логи BGP на R1 | `/system logging add topics=bgp action=memory` → `/log print topics=bgp` |
| Статус туннеля | `/interface wireguard peers print` (active, last-handshake) |
| Маршруты политики на R1 | `/ip route print where distance=20` |

### 12.3 Типовые сбои

| Симптом | Вероятная причина | Что делать |
|---|---|---|
| Сессия BGP не Established | firewall не пропускает TCP 179; неверный ASN; не включён `multihop` (R2); instance без `as` либо дубликаты instance (§8) | `birdc show protocols all to_r1`, `/routing/bgp/session print`, `/routing/bgp/instance print`, `tcpdump -ni eth0 port 179` |
| `connection add`: «unknown parameter address-families/router-id» | на ROS 7.21 этих параметров нет: as/router-id задаются на instance, семейство — `afi` (§8, §10.5) | `/routing/bgp/instance print`, `/routing/bgp/connection print` |
| Пир WireGuard не handshake: «unknown parameter endpoint» | в ROS 7.x используется `endpoint-address=` + `endpoint-port=` (§5) | `/interface wireguard peers print detail` |
| Сессия Established, но маршрутов нет | пустой `export to_r1`; ошибка в фильтре | `birdc show route export to_r1`; `bird -p` |
| На R1 маршрут есть, но не активен (`s`/`i`) | next-hop недостижим (туннель не поднят) | `/interface wireguard peers print`, `ping 10.10.0.1`, `ip route get 10.10.0.1` на R1 |
| Трафик идёт не через тот выход | маршрут не установился / конфликт специфичности / старый маршрут в кэше | `/ip route print detail where dst-address=<префикс>`; перепроверить список в bird |
| «Через R2» не работает, ping через туннель есть | нет masquerade на R2 или нет маршрута `172.16.0.0/24` на R2; закрыт forward | этапы 2.1–2.3, `/ip firewall log` |
| Ошибка bird `Invalid gw address` | присваивание `gw` в фильтре для маршрутов без `from` (нюанс BIRD 3) | использовать `bgp_next_hop` (как в инструкции), не `gw` |
| Обрывы/зависания больших загрузок через туннель | PMTU | MSS-clamp этап 3.4 |
| После правки конфига bird «молчит» | ошибка синтаксиса | `bird -p -c /etc/bird/bird.conf` |

### 12.4 Перспектива: переход на полные таблицы

Когда появится BGP от провайдеров (или подключите route collector), статические списки можно заменить на фильтр по AS-path — конфигурация R1/R2/туннеля не меняется:

```
filter to_r1_by_as {
  # трафик к AS64512 — через R2, к AS64513 — через R1, остальное — default
  if (bgp_path.last = 64512) then { bgp_next_hop = 10.10.0.1; accept; }
  if (bgp_path.last = 64513) then { bgp_next_hop = 11.11.11.11; accept; }
  reject;
}
```

---

## 13. Итоговый чек-лист приёмки

**Сеть и туннель**

- [ ] R1: LAN `172.16.0.1/24`, WAN `<R1_WAN_IP>`, default через `11.11.11.11`
- [ ] R2: WAN `<R2_WAN_IP>`, default через `22.22.22.22`, маршрут `172.16.0.0/24 → 10.10.0.2`
- [ ] WireGuard активен с обоих сторон (`active=yes`, handshake обновляется)
- [ ] NAT: R1 — только `ether1`; R2 — маскарад в `ether1`

**Управление маршрутизацией**

- [ ] bird3 установлен на Debian, сервис работает
- [ ] Список «через R2» заполнен в `via_r2` (маркер `via 172.16.0.1`)
- [ ] Список «через R1» заполнен в `via_r1` (маркер `blackhole`)
- [ ] Фильтр `export_to_r1` задаёт `bgp_next_hop` `10.10.0.1` / `11.11.11.11`
- [ ] BGP-сессии R1↔bird (и R2↔bird) Established
- [ ] На R1 активные маршруты списков с правильными gateway
- [ ] `traceroute` подтверждает: список R2 → через `10.10.0.1`/`22.22.22.22`; список R1 → через `11.11.11.11`; остальное → через R1

**IPv6**

- [ ] ULA на LAN (`fd16:16::/64`) и туннеле (`fd10:10::/64`), RA работает
- [ ] `forward=yes` на R1 и R2, ICMPv6 разрешён
- [ ] BGP dual-stack (`ip,ipv6`) Established
- [ ] Готовность к глобальному IPv6: план этапа 11 согласован (префиксы, default, заполнение v6-списков)

**Эксплуатация**

- [ ] Процедура добавления AS отработана на одном тестовом префиксе
- [ ] Мониторинг настроен (`birdc show protocols`, `/routing/bgp/session print`)
- [ ] Резерв: при недоступности R2/туннеля весь трафик автоматически идёт через R1 (default) — проверено отключением туннеля
