# Optimal Hardware Configuration & Cabling Plan (v5 – Final)

---

## 1. HARDWARE INVENTORY & SPECIFICATIONS

### 1.1 Laptop – ASUS ProArt P16 (H7606WX-XH99T)

| Category | Details |
|----------|---------|
| **Video** | 1x HDMI 2.1 FRL (4K) |
| **Audio** | 1x 3.5mm Combo Audio Jack |
| **USB** | 1x USB 4.0 Gen 3 Type-C (40 Gbps, DisplayPort Alt Mode, Power Delivery) |
| | 1x USB 3.2 Gen 2 Type-C (10 Gbps, DisplayPort, Power Delivery) |
| | 2x USB 3.2 Gen 2 Type-A (10 Gbps) |
| **Other** | SD Express 7.0 Card Reader, 1x DC-in |
| **Wireless** | WiFi 7, Bluetooth |
| **Power** | DC-in (typ. 330W GaN adapter); also supports 240W rectangular connector adapter (20V DC, 12A) |

### 1.2 AI Supercomputer – NVIDIA DGX Spark

| Category | Details |
|----------|---------|
| **Video** | 1x HDMI 2.1a |
| **USB** | 1x USB-C with Power Delivery (240W input from PSU) |
| | 3x USB-C standard (no PD, typ. USB 3.2 Gen 2x2, 20 Gbps) |
| **Network** | 2x QSFP Network Connectors (ConnectX-7 SmartNIC, up to 200 Gb/s per port) |
| | 1x RJ-45 Ethernet / 10 GbE |
| **Wireless** | WiFi 7 (802.11be, Triple band 2x2) |
| **Power** | External 240W PSU (rear panel, USB-C PD) |
| **Note** | No USB-A or USB-B ports. Only USB-C. |

### 1.3 Desktop PC (Fallback/Headless) – Megaport 204664

| Category | Details |
|----------|---------|
| **CPU** | Intel Core i7-10700K (Comet Lake, ~3.6 GHz, 8C/16T) |
| **RAM** | 32 GB |
| **GPU** | ZOTAC GAMING GeForce RTX 3080 Ti Trinity OC (ZT-A30810J-10P), 12 GB GDDR6X |
| **Video Out** | 3x DisplayPort 1.4a (up to 7680×4320@60Hz), 1x HDMI 2.1 (up to 7680×4320@60Hz) |
| **Network** | 2x Intel I225-V 2.5 GbE (1 active, 1 disconnected) |
| | 1x Realtek USB 2.5 GbE (disconnected) |
| | Intel WiFi 6E AX210 160MHz |
| **OS** | Windows 11 Home (Build 26200) |
| **Power** | Internal PSU (standard IEC C13/C14 power cable) |
| **Role** | Headless system, accessed primarily via Remote Desktop. DisplayPort cable to monitor as emergency fallback only. |

### 1.4 External SSD – Sabrent EC-T3NS Thunderbolt 3 NVMe Enclosure

| Category | Details |
|----------|---------|
| **Enclosure** | Sabrent EC-T3NS, Tool-Free Aluminum, Thunderbolt 3 certified |
| **Interface** | Thunderbolt 3 (PCIe x2) – must connect to a Thunderbolt port |
| **Max Speed** | ~1,600 MB/s read (TB3 PCIe x2 limit) |
| **Internal SSD** | Samsung 990 PRO (user-installed) |
| **Connector** | USB-C (Thunderbolt 3) |
| **Power** | Bus-powered |
| **Note** | Will NOT work at full speed on standard USB-C (10 Gbps) ports. May not be recognized at all depending on controller. Must connect to a Thunderbolt 3/4 port. |

### 1.5 Display – Dell UltraSharp 34 Monitor (U3425WE)

| Category | Details |
|----------|---------|
| **Video In** | 1x HDMI 2.1 (HDCP 1.4/2.2) – up to 3440×1440@100Hz |
| | 1x DisplayPort 1.4 (HDCP 1.4/2.2) – up to 3440×1440@120Hz |
| **Audio** | 1x Audio Line-Out |
| **Upstream** | 1x Thunderbolt 4 Upstream (Video/Data, DP Alt, PD 90W, 40 Gbps) |
| | 1x USB-C Upstream (Data only, 10 Gbps, USB 3.2 Gen2) |
| **Downstream** | 1x Thunderbolt 4 Downstream (Daisy Chain, Video/Data, PD 15W, 40 Gbps) |
| | 4x USB-A Downstream (SuperSpeed 10 Gbps, USB 3.2 Gen2) |
| | 2x USB-C Downstream Quick Access (Data + 15W charging, 10 Gbps) |
| | 1x USB-A Downstream Quick Access (BC1.2 charging, 10 Gbps) |
| **Network** | 1x RJ45 2.5 GbE |
| **Power** | External 180W adapter (incl. 90W PD passthrough via TB4 upstream) |
| **Feature** | Built-in KVM Switch (2 computers). Also functions as a Thunderbolt hub with daisy-chain downstream port. |

### 1.6 Docking Station – CalDigit TS4

| Category | Details |
|----------|---------|
| **Video** | 1x DisplayPort 1.4 (up to 8K@60Hz; single 8K or dual 4K/6K@60Hz depending on host) |
| **Audio** | 1x Front Combo 3.5mm In/Out |
| **Thunderbolt** | 3x Thunderbolt 4 (Host + 2x Downstream, 40 Gb/s, DP Alt Mode, 15W PD per downstream) |
| **USB** | 5x USB-A 10 Gb/s (USB 3.2 Gen 2), 7.5W each |
| | 3x USB-C 10 Gb/s (USB 3.2 Gen 2): 1x front 20W PD, 2x 7.5W |
| **Other** | SD/microSD Card Reader UHS-II 4.0 (312 MB/s) |
| **Network** | 1x RJ45 2.5 GbE |
| **Power** | External 240W GaN PSU (98W PD to host) |
| **Note** | No KVM switch. Ethernet only functional over Thunderbolt hosts (not plain USB-C). |

### 1.7 Switch – TP-Link TL-SX1008

| Category | Details |
|----------|---------|
| **Ports** | 8x RJ45 Multi-Gigabit (100M / 1G / 2.5G / 5G / 10G), Auto-Negotiation, Auto-MDI/MDIX |
| **Performance** | Switching capacity: 160 Gbps; Packet forwarding: 119 Mpps; MAC table: 32K; Buffer: 2 Mbit; Jumbo Frames: 10 KB |
| **Power** | Internal AC 100-240V PSU (max 31.2W) |
| **Management** | Unmanaged |

### 1.8 Router – ASUS RT-BE88U

| Category | Details |
|----------|---------|
| **USB** | 1x USB-A 3.2 Gen 1 (5 Gbps) |
| **Network** | 1x RJ-45 Ethernet WAN/LAN, 10 Gbps |
| | 1x RJ-45 Ethernet 10G SFP+ |
| | 1x 2.5G RJ45 WAN/LAN |
| | 3x 2.5G RJ45 LAN |
| | 4x 1G RJ45 10/100/1000 Mbps LAN |
| **Wireless** | WiFi 7 (802.11be) |
| **Power** | External 19V/3.42A PSU (~65W) |

### 1.9 UPS – CyberPower CP1500PFCLCD PFC Sinewave

| Category | Details |
|----------|---------|
| **Outlets** | 6x AC (NEMA 5-15R) Battery + Surge |
| | 6x AC (NEMA 5-15R) Surge only (1445 Joule) |
| **USB** | 1x USB-A 3.1 Charging, 1x USB-C 3.1 Charging |
| **Management** | 1x USB-B (HID), 1x Serial (DB-9) |
| **Network Protection** | 2x RJ45 10/100 Surge + PoE Protection (In/Out) |
| **Capacity** | 1500VA / 1000W, Sine Wave Output, 120V ±5%, 60Hz ±1% |
| **Runtime** | ~2.5 min at full load (1000W), ~10 min at half load (500W) |
| **AVR** | 88-144V input → stabilized without battery |
| **Recharge** | 8 hours (lead-acid, user-replaceable RB1290X2) |
| **Input** | 1x NEMA 5-15P (right angle, 45° offset, 5 ft cord) |
| **Dimensions** | 3.9 × 11 × 14" (99 × 279 × 356 mm), 24.9 lbs (11.3 kg) |

---

## 2. CORE ARCHITECTURE: One Cable to the Laptop (Thunderbolt 4 Daisy-Chain)

The central principle: **A single USB4/TB4 cable** connects the laptop to the entire infrastructure. The CalDigit TS4 is the hub, and the Dell Monitor extends the chain with its own TB4 downstream port.

### The Chain:

```
ASUS ProArt P16 Laptop
       │
       │ USB4 (40 Gbps) ← only cable to the laptop
       ▼
┌──────────────────────────┐
│    CalDigit TS4          │   (Thunderbolt 4 Dock, 98W PD to laptop)
│                          │
│  Host ← Laptop (USB4)    │
│                          │
│  TB4 Downstream 1 ───────┼──→ WAVLINK USB4-to-10GbE Adapter → Cat6a → Switch
│  TB4 Downstream 2 ───────┼──→ Dell U3425WE Monitor (TB4 Upstream)
│                          │          │
│  DisplayPort 1.4 ────────┼──→ (available for optional 2nd monitor)
│  2.5 GbE RJ45 ───────────┼──→ LEAVE EMPTY (network loop risk!)
│  5x USB-A (10 Gbps) ─────┼──→ Peripherals (ext. SSDs, printers etc.)
│  3x USB-C (10 Gbps) ─────┼──→ Peripherals
│  SD / microSD ───────────┼──→ Card reader
│  Audio 3.5mm ────────────┼──→ Headphones / Microphone
│  240W GaN PSU ───────────┼──→ UPS (Battery + Surge)
└──────────────────────────┘
                                       │
                          Dell Monitor TB4 Downstream
                                       │
                                       ▼
                              Sabrent EC-T3NS SSD
                              (TB3, up to ~1,600 MB/s)
```

### What runs through the single laptop cable:
- **Video:** 3440×1440 to Dell Monitor (via TB4 daisy-chain)
- **10G Network:** via WAVLINK adapter on TS4 TB4 downstream
- **High-Speed Storage:** Sabrent SSD via Monitor TB4 downstream (extended daisy-chain)
- **USB Data:** Keyboard, mouse, storage (via Monitor KVM + TS4 ports)
- **Power:** 98W Power Delivery to laptop
- **Audio:** via TS4 or Monitor

### What NOT to connect:
- **CalDigit 2.5 GbE port:** Leave empty. The laptop already has 10G via WAVLINK adapter. Two cable paths to the same switch create a network loop (broadcast storm). WiFi 7 serves as the natural failover.
- **Dell Monitor 2.5 GbE port:** Leave empty. Both primary computers (laptop + DGX Spark) have their own 10G connections. The monitor LAN would cause IP conflicts when switching KVM.

### Sabrent SSD – Bandwidth Note:
The 40 Gbps from the laptop are shared dynamically. When the 10G network is idle, the SSD has nearly full bandwidth and operates at up to ~1,600 MB/s. During simultaneous heavy 10G network usage, the SSD throughput may temporarily dip. The Thunderbolt controller in the laptop manages this allocation automatically.

Alternative placement: If you frequently connect/disconnect the SSD and don't want to reach behind the monitor, swap it with the WAVLINK adapter – put the SSD on a TS4 TB4 downstream and the WAVLINK on the Monitor TB4 downstream. Both work identically.

---

## 3. BANDWIDTH ANALYSIS: 40 Gbps Is Sufficient

Thunderbolt 4 dynamically allocates the 40 Gbps between display and data.

### Display Bandwidth (Dell U3425WE)
| Parameter | Value |
|-----------|-------|
| Resolution | 3440 × 1440 |
| Refresh Rate | 100 Hz (via TB4) |
| Color Depth | 10-bit (30-bit RGB) |
| **Required Bandwidth** | **~16.5 Gbps** (with DSC significantly less, ~8-10 Gbps) |

### Data Bandwidth
| Device | Max Bandwidth |
|--------|--------------|
| WAVLINK 10GbE Adapter | 10 Gbps |
| Sabrent SSD (TB3 PCIe x2) | ~12.8 Gbps (~1,600 MB/s) |
| USB Peripherals (keyboard, mouse etc.) | < 0.5 Gbps |
| **Data Total** | **~23.3 Gbps (theoretical peak if all simultaneous)** |

### Total Budget
| Channel | Requirement |
|---------|------------|
| Display (with DSC) | ~8-10 Gbps |
| Data (peak all devices) | ~23.3 Gbps |
| **Theoretical Peak Total** | **~31-33 Gbps of 40 Gbps** |

→ **Result: Still no bottleneck under normal usage.** In practice, 10G network and SSD are rarely maxed simultaneously. The Thunderbolt controller dynamically prioritizes display, then allocates remaining bandwidth to data devices. Worst case during simultaneous heavy SSD + 10G transfer: both may temporarily throttle slightly, but display remains unaffected.

---

## 4. DISPLAY & KVM SETUP (Dell U3425WE)

The Dell U3425WE has a built-in **KVM switch for 2 computers** and all three video inputs are used.

### Computer 1 (KVM Channel 1): Laptop (via daisy-chain from CalDigit TS4)

| From | To | Cable | Result |
|------|----|-------|--------|
| CalDigit TS4 **TB4 Downstream 2** | Monitor **TB4 Upstream** | **TB4 cable (0.8-1m, certified)** | Video 3440×1440@100Hz + USB hub + KVM |

### Computer 2 (KVM Channel 2): NVIDIA DGX Spark (direct to monitor)

| From | To | Cable | Result |
|------|----|-------|--------|
| DGX Spark **HDMI 2.1a** | Monitor **HDMI 2.1** | **HDMI 2.1 Ultra High Speed (1-2m)** | Video 3440×1440@100Hz |
| DGX Spark **USB-C** (USB 3.2 Gen2x2, no PD) | Monitor **USB-C Upstream** (Data only, 10 Gbps) | **USB-C 3.2 Gen2 cable (1m)** | USB data for KVM (keyboard, mouse) |

### Computer 3 (No KVM – Emergency Fallback): Megaport Desktop PC

| From | To | Cable | Result |
|------|----|-------|--------|
| Megaport PC **DisplayPort 1.4a** (ZOTAC RTX 3080 Ti) | Monitor **DisplayPort 1.4** | **DisplayPort 1.4 cable (1-2m)** | Video 3440×1440@120Hz (fallback only) |

> **Important:** The KVM switch only supports 2 channels, so the Megaport PC has no keyboard/mouse through the monitor. This DP connection is emergency-only for when Remote Desktop is unavailable. To use it locally, temporarily plug a USB keyboard/mouse directly into the PC.

### KVM Operation
- **Keyboard & Mouse** → connect to USB-A downstream ports on the Dell Monitor
- Switch between laptop and DGX Spark via Dell Display Manager (DDM) hotkey or monitor OSD
- In laptop mode: Video + USB arrive via TB4 daisy-chain from CalDigit
- In DGX Spark mode: Video via HDMI, USB via separate USB-C cable
- Megaport PC: Access primarily via Remote Desktop over the network. Switch monitor input to DP manually via OSD only when needed.

---

## 5. NETWORK TOPOLOGY

### 10G for primary devices, 2.5G for fallback PC

```
Internet
   │
   ▼
┌─────────────────────┐
│  ASUS RT-BE88U      │  (WiFi 7 Router)
│  WAN: ISP connection│
│  10G RJ45 ──────────┼──── to TP-Link Switch (Port 1) via Cat6a
└─────────────────────┘
          │ 10G Cat6a
          ▼
┌─────────────────────┐
│  TP-Link TL-SX1008  │  (8-Port 10G/Multi-Gig Switch)
│  Port 1: ← Router   │  10G
│  Port 2: → DGX Spark│  10G (built-in 10GbE RJ-45)
│  Port 3: → Laptop   │  10G (via WAVLINK adapter on CalDigit TS4 TB4)
│  Port 4: → Megaport │  2.5G (Intel I225-V, auto-negotiated)
│  Port 5-8: available│  for NAS, future devices
└─────────────────────┘
```

### Network Cables
| Connection | Cable | Speed |
|------------|-------|-------|
| Router 10G RJ45 ↔ Switch | Cat6a (1-3m) | 10G |
| Switch ↔ DGX Spark | Cat6a (1-3m) | 10G |
| Switch ↔ WAVLINK Adapter (Laptop via TS4) | Cat6a (1-3m) | 10G |
| Switch ↔ Megaport PC (Intel I225-V) | Cat6a (1-3m) | 2.5G |

**Do NOT connect:**
- Dell Monitor 2.5 GbE port to Switch → Loop risk during KVM switching
- CalDigit TS4 2.5 GbE port to Switch → Loop risk; laptop already has 10G

---

## 6. ADDITIONAL HARDWARE REQUIRED

### ✅ RECOMMENDED: WAVLINK USB4-to-10GbE Adapter

| Product | Price (approx.) | Connection |
|---------|-----------------|------------|
| **WAVLINK USB4 to 10GbE (AQC113-B1)** | ~$60-70 | CalDigit TS4 TB4 Downstream 1 |

- Multi-Gig auto-negotiation (10G/5G/2.5G/1G)
- Bus-powered (no external PSU)
- Driver required for Windows (macOS native)
- Aluminum housing with passive cooling

### 🟡 OPTIONAL: USB-C to DisplayPort Cable (for DGX Spark)

| Product | Description |
|---------|-------------|
| **USB-C to DisplayPort 1.4 cable** | DGX Spark USB-C → Monitor DP-In → 120Hz instead of 100Hz via HDMI |

> **Note:** NVIDIA recommends HDMI as fallback if USB-C/DP display issues arise. HDMI is the safer choice. Also: the DP input is now used by the Megaport PC, so this option is only viable if you remove the Megaport's DP connection.

---

## 7. UPS / POWER DISTRIBUTION

### CyberPower CP1500PFCLCD – Connection Plan

**Battery + Surge Outlets (6x)** – critical devices:
| Outlet | Device | Consumption (approx.) |
|--------|--------|----------------------|
| 1 | DGX Spark PSU (240W) | ~170W under load |
| 2 | Dell Monitor PSU (180W) | ~80W typical |
| 3 | TP-Link Switch (internal PSU) | ~31W max |
| 4 | ASUS Router (65W PSU) | ~40W typical |
| 5 | CalDigit TS4 PSU (240W GaN) | ~50W typical |
| 6 | Reserve | — |

**Surge Only Outlets (6x)** – non-critical devices:
| Outlet | Device |
|--------|--------|
| 1 | Laptop PSU (330W/240W, for GPU full load) |
| 2 | Megaport Desktop PC (internal PSU) |
| 3-6 | Lamps, chargers, misc. |

### Power Budget (Battery Side)
| Device | Typical Consumption |
|--------|-------------------|
| DGX Spark | ~170W |
| Dell Monitor | ~80W |
| TP-Link Switch | ~25W |
| ASUS Router | ~40W |
| CalDigit TS4 | ~50W |
| **Total** | **~365W** |

→ At **365W load**: UPS (1000W) provides approx. **~8-10 minutes** runtime – sufficient for clean shutdown.

---

## 8. COMPLETE CABLE LIST

| # | Cable | Length | Purpose | Buy? |
|---|-------|--------|---------|------|
| 1 | **Thunderbolt 4 cable** (40 Gbps, Intel-certified) | 0.8m | Laptop USB4 → CalDigit TS4 Host | ✅ Included with TS4 |
| 2 | **Thunderbolt 4 cable** (40 Gbps, Intel-certified) | 0.8-1m | CalDigit TS4 TB4-Down → Dell Monitor TB4-Up | ⚠️ Buy (~$25-30) |
| 3 | **HDMI 2.1 Ultra High Speed (48 Gbps)** | 1-2m | DGX Spark → Monitor HDMI | ⚠️ Buy |
| 4 | **USB-C 3.2 Gen2 cable** (10 Gbps) | 1m | DGX Spark → Monitor USB-C Upstream (KVM data) | ⚠️ Buy |
| 5 | **DisplayPort 1.4 cable** | 1-2m | Megaport PC (RTX 3080 Ti) → Monitor DP-In (fallback) | ⚠️ Buy |
| 6 | **Cat6a Ethernet** (4 pcs) | 1-3m | Router↔Switch, Switch↔DGX, Switch↔WAVLINK, Switch↔Megaport | ⚠️ Buy |
| 7 | **WAVLINK USB4-to-10GbE Adapter** | — | CalDigit TS4 TB4-Down → Switch | ⚠️ Buy (~$60-70) |
| 8 | **Thunderbolt 3/4 cable** (for Sabrent SSD) | 0.3-0.5m | Dell Monitor TB4-Down → Sabrent EC-T3NS | ⚠️ Check if included with enclosure, else buy |
| 9 | **USB-B to USB-A cable** | 1-2m | UPS Management → Laptop USB-A (see Note 8) | ⚠️ Check (UPS box?) |
| 10 | **IEC C13/C14 power cable** | 1-2m | Megaport PC → UPS Surge Only | ⚠️ Check (usually included with PC) |
| 11 | **Power cables / PSUs** | various | All other devices → UPS | ✅ Included with each device |

### Thunderbolt 4 Cable – Buying Guide

For Thunderbolt 4, Intel's certification mandates that **every certified cable** must deliver full 40 Gbps regardless of whether it is active or passive. There is no fallback to lower speeds – a certified cable either works at 40 Gbps or it's defective.

→ Simply buy an **Intel-certified TB4 cable** in the required length (e.g. CalDigit, Cable Matters, or Spigen, ~$25-30 for 1m). Active cables only become relevant beyond 2m – not necessary for a desk setup.

---

## 9. COMPLETE WIRING DIAGRAM

```
                                    ┌──────────────────────────────────────┐
                                    │       Dell U3425WE Monitor           │
                                    │                                      │
                                    │  [TB4 Upstream] ← from CalDigit TS4  │
                                    │  [HDMI In] ← from DGX Spark          │
                                    │  [USB-C Upstream] ← from DGX Spark   │
                                    │  [DP 1.4 In] ← from Megaport PC      │
                                    │                                      │
                                    │  [TB4 Downstream] → Sabrent SSD      │
                                    │  [USB-A Down]: Keyboard, Mouse (KVM) │
                                    │  [2.5GbE RJ45]: EMPTY (loop risk)    │
                                    └──────────────────────────────────────┘
                                     ▲        ▲       ▲        ▲       │
                                TB4 cable  HDMI 2.1  USB-C   DP 1.4   TB4
                                     │        │       │        │       │
┌──────────────┐  USB4 (40G)  ┌──────┴─┐  ┌───┴───────┴──┐  ┌─┴────┐  ▼
│ ASUS ProArt  │◄════════════►│CalDigit│  │ NVIDIA DGX   │  │Mega- │ Sabrent
│ P16 Laptop   │ (1 cable:    │  TS4   │  │ Spark        │  │port  │ EC-T3NS
│ H7606WX      │  Video,Data, │        │  │              │  │PC    │ SSD
│              │  98W PD)     │ TB4-D1 │→ WAVLINK 10GbE  │  │      │
│              │              │ TB4-D2 │→ Dell Monitor   │  │      │
│  [HDMI 2.1]  │ (free)       │ 2.5GbE │ EMPTY           │  │      │
│  [USB-A x2]  │ (periph.)    │ DP 1.4 │ (free/2nd mon)  │  │      │
│  [DC-in]     │ ← 330W PSU   └────────┘  │  [10GbE]→Sw  │  │[I225]│
└──────────────┘                          │  [240W PD]←PSU│→Switch │
                                          └───────────────┘ └──────┘

          ┌─────────────────────────────────────────┐
          │        TP-Link TL-SX1008 Switch         │
          │  Port 1: ← Router (10G)                 │
          │  Port 2: ← DGX Spark (10G)              │
          │  Port 3: ← WAVLINK/Laptop (10G)         │
          │  Port 4: ← Megaport PC (2.5G)           │
          │  Port 5-8: available (NAS etc.)         │
          └──────────────────┬──────────────────────┘
                             │ 10G Cat6a
                             ▼
          ┌─────────────────────────────────────────┐
          │         ASUS RT-BE88U Router            │
          │    10G RJ45 → Switch                    │
          │    WiFi 7 (Laptop failover + mobile)    │
          │    WAN → Internet                       │
          └─────────────────────────────────────────┘

┌─────────────────────────────────────────────────┐
│  CyberPower CP1500PFCLCD UPS                    │
│  Battery+Surge: DGX, Monitor, Switch,           │
│                 Router, CalDigit TS4            │
│  Surge Only: Laptop PSU (330W), Megaport PC,    │
│              misc.                              │
│  USB-B Mgmt → see Note 8 (TBD)                  │
└─────────────────────────────────────────────────┘
```

---

## 10. NOTES & TIPS

1. **One-Cable Principle:** In normal operation, only the USB4 cable from the CalDigit TS4 plugs into the laptop. Everything runs through it: monitor, 10G network, SSD, peripherals, 98W charging. Undocking = unplug one cable.

2. **GPU Full Load (RTX 5090):** The 98W via CalDigit TS4 is sufficient for normal workloads. When the RTX 5090 runs at full load, additionally connect the 240W/330W laptop PSU directly to DC-in (plugged into UPS Surge Only outlet).

3. **DGX Spark Power:** The DGX Spark **must** use its supplied 240W PSU. Other adapters may cause reduced performance or boot failures.

4. **Laptop HDMI 2.1 Port:** Stays free as reserve – e.g. for a second monitor, presentations, or as fallback if the TB4 daisy-chain has issues.

5. **Laptop USB-A Ports (2x):** Free for direct peripherals (USB drives, devices that don't need to go through the TS4).

6. **Network Failover:** The laptop has WiFi 7 as a natural failover if the wired 10G connection (WAVLINK) drops. No second Ethernet cable needed.

7. **KVM Switching:** Dell Display Manager (DDM) supports configuring a hotkey to conveniently switch between laptop and DGX Spark via keyboard shortcut – no need to reach for the monitor OSD. The Megaport PC is not part of KVM; switch to its DP input manually via OSD when needed.

8. **UPS Management:** The DGX Spark has no battery and no USB-A/USB-B ports – it cannot directly receive the UPS shutdown signal. Options to resolve:
   - **Option A:** Connect UPS USB-B to **Laptop USB-A**. Run Network UPS Tools (NUT) on the laptop as server, and configure the DGX Spark as a NUT client. On low battery, the laptop sends a shutdown command to the DGX Spark via SSH/network. Requires the laptop to be running during power events.
   - **Option B:** Use a **USB-B to USB-C adapter/cable** directly to the DGX Spark. Compatibility with DGX OS (Ubuntu-based, ARM) needs to be tested – HID UPS support on USB-C is not guaranteed.
   - **To be decided** once the setup is running and usage patterns are clear.

9. **Megaport PC – Headless Operation:** Primary access via Microsoft Remote Desktop or PowerToys over the 2.5G network connection. The DisplayPort cable to the monitor is for emergency access only. Keep a USB keyboard/mouse nearby to plug directly into the PC if Remote Desktop is unavailable.

10. **Sabrent SSD Placement:** Connected to the Dell Monitor's TB4 Downstream port. If you prefer easier physical access (frequent connect/disconnect), swap positions with the WAVLINK adapter – put the SSD on the TS4 TB4 downstream and the WAVLINK on the Monitor TB4 downstream. Both configurations work identically in terms of bandwidth and performance.

---

## 11. SOFTWARE CONFIGURATION & PERFORMANCE TUNING

### 11.1 KVM Hotkey Setup (Dell Display Manager)

The Dell U3425WE supports DDC/CI, allowing software to send input-switching commands to the monitor.

**On the ASUS Laptop (Windows 11):**

1. Download and install **Dell Display Manager (DDM)** from the Dell support website.
2. Open DDM and navigate to the **Input Manager** tab.
3. Verify that **Thunderbolt** is assigned to the Laptop (USB4) and **HDMI** is assigned to the DGX Spark's USB-C data cable.
4. In the **KVM Switch Shortcut** section, click the shortcut field and press your desired key combination (e.g. `Ctrl + Alt + K`).
5. Pressing this shortcut while on the laptop will command the monitor to switch video to HDMI and redirect USB peripherals (keyboard, mouse) to the DGX Spark.

**Switching back (DGX Spark → Laptop):**

- **Hardware method (recommended):** The Dell U3425WE has a small joystick on the lower-right rear edge. In the monitor OSD, assign "KVM Switch" to one of the joystick shortcut directions (e.g. joystick left). One quick tap switches back to the laptop with full keyboard/mouse.
- **Software method (Linux):** Dell offers a CLI tool for Ubuntu-based systems. On DGX OS, you could install `ddm` and create a bash script bound to a hotkey that runs `ddm -setactiveinput Thunderbolt` to force the monitor back to the laptop input.

### 11.2 Jumbo Frames (MTU 9000) – Unleashing 10G Network Speed

By default, Windows sends data in 1,500-byte packets (MTU 1500). At 10 Gbps, the CPU wastes significant overhead managing millions of tiny packets per second. Setting Jumbo Frames to 9,000 bytes reduces overhead by ~6x and allows the 10G link to reach full throughput.

**Enable on ASUS Laptop (Windows 11):**

1. Right-click Start → **Device Manager**.
2. Expand **Network adapters**.
3. Right-click the WAVLINK adapter (listed as **Marvell AQtion 10Gbit Network Adapter** or similar) → **Properties**.
4. Go to the **Advanced** tab.
5. Find **Jumbo Packet** (or Jumbo Frame) in the list.
6. Change value from `Disabled` (or `1514`) to **`9014 Bytes`**.
7. Click OK. The connection will briefly drop for 3-5 seconds while the adapter restarts.

**Enable on DGX Spark (Linux):**

```bash
# Temporary (resets on reboot):
sudo ip link set eth0 mtu 9000

# Permanent (via netplan, typical for DGX OS / Ubuntu):
# Edit /etc/netplan/01-netcfg.yaml and add mtu: 9000 under the 10GbE interface
sudo netplan apply
```

**Verify with ping test (from laptop to DGX Spark):**

```
ping -f -l 8972 <DGX_SPARK_IP>
```

- `-f` = do not fragment
- `-l 8972` = 9000 bytes minus 28 bytes header overhead

If you get a normal reply, Jumbo Frames are working end-to-end. If you get "Packet needs to be fragmented but DF set", the DGX Spark is still at MTU 1500.

**Note:** The TP-Link TL-SX1008 supports Jumbo Frames up to 10 KB natively – no configuration needed on the switch.

### 11.3 Sabrent SSD Write Cache (Better Performance Policy)

Windows defaults external drives (including Thunderbolt) to "Quick Removal" policy, which disables write caching and significantly reduces write speeds.

1. Connect the Sabrent SSD.
2. Open **Device Manager** → expand **Disk drives**.
3. Right-click the Samsung 990 PRO (Sabrent) → **Properties**.
4. Go to the **Policies** tab.
5. Select **Better performance** instead of "Quick removal".
6. Check **Enable write caching on the device**.
7. Click OK.

> **Important:** With this setting, you must always use "Safely Remove Hardware" in the Windows system tray before unplugging the SSD. Pulling the cable without ejecting risks data corruption.

### 11.4 Network Metric – Force 10G Over WiFi

The laptop is connected to both WiFi 7 and 10G wired (WAVLINK). Windows may sometimes route traffic over WiFi instead of the faster cable. Force priority on the 10G adapter:

1. Press `Win + R`, type `ncpa.cpl`, press Enter.
2. Right-click the **Marvell 10G adapter** → **Properties**.
3. Double-click **Internet Protocol Version 4 (TCP/IPv4)**.
4. Click **Advanced**.
5. Uncheck **Automatic metric** and enter **`1`** in the Interface metric field.
6. Click OK on all dialogs.

The lower the metric, the higher the priority. Value `1` makes the 10G wired connection the absolute first choice for all network traffic.

### 11.5 Multi-Threaded File Transfer (Robocopy)

Dragging files via Windows Explorer uses a single thread, which cannot saturate a 10G link. Use Robocopy with multi-threading for large dataset transfers:

```
robocopy C:\Path\To\Dataset Z:\AI_Workspace /MT:32 /Z /R:1 /W:1
```

- `/MT:32` = 32 parallel copy threads (saturates 10G + Jumbo Frames)
- `/Z` = restartable mode (resumes on failure)
- `/R:1` = retry once on failure
- `/W:1` = wait 1 second between retries

This is dramatically faster than Explorer for transferring thousands of small files (images, text files) or large datasets to the DGX Spark.

### 11.6 VS Code Remote-SSH (Development Workflow)

The recommended workflow for developing on the DGX Spark: run **Visual Studio Code** on the laptop with the **Remote - SSH** extension. The VS Code UI runs locally on Windows, but the terminal, code execution, and debugging happen natively on DGX OS with full access to the Blackwell GPU.

**Setup:**

1. Install VS Code on the ASUS laptop.
2. Install the **Remote - SSH** extension from the VS Code marketplace.
3. Generate an SSH key pair on the laptop (avoids password prompts):

```powershell
ssh-keygen -t ed25519 -C "proart-p16"
```

4. Copy the public key to the DGX Spark:

```powershell
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh user@<DGX_SPARK_IP> "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

5. In VS Code, press `Ctrl + Shift + P` → **Remote-SSH: Connect to Host** → enter `user@<DGX_SPARK_IP>`.
6. VS Code opens a remote session. Install Python/AI extensions on the remote side, and you're coding on the Blackwell GPU as if it were local.

This workflow runs seamlessly over the 10G connection with virtually zero latency.