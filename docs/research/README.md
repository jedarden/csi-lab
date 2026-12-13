# Research sources and reuse boundaries

This index collects sources already referenced by the project guides. It records
why they matter and what they do not establish for CSI Lab; it is not a new
literature review or a claim that upstream behavior was revalidated here.

| Source | Intended use | Boundary |
| --- | --- | --- |
| [Espressif ESP-CSI](https://github.com/espressif/esp-csi) | Initial firmware and CSV export reference | Match the exact chip, configuration, and ESP-IDF requirements; this repo vendors no firmware |
| [Pinned router receiver](https://github.com/espressif/esp-csi/tree/8633d67152db2808f141cc1595970aa9cf406045/examples/get-started/csi_recv_router) | Previously inspected single receiver + AP starting point | AP compatibility, board target, installed firmware, and physical capture remain unverified |
| [Spaxel](https://git.ardenone.com/jedarden/spaxel) | Existing firmware, streaming, recording, and localization work to inspect/reuse | Its binary recordings need an adapter; simulator results do not establish this project's physical accuracy |
| [Orientation and activity study](https://arxiv.org/abs/2210.05078) | Motivation for orientation/activity experiments | Published results do not transfer to our room, radio configuration, or evaluation split |
| [FreeSense identity](https://arxiv.org/abs/1608.03430) | Motivation for later enrolled-person research | No enrolled identity dataset/model or unknown-person rejection evidence exists here |
| [DensePose from Wi-Fi](https://arxiv.org/abs/2301.00250) | Background for distinguishing sensing research from a pose claim | This project contains no pose model and has no joint-level or multi-person tracking evidence |
| [Linux USB/IP protocol](https://docs.kernel.org/usb/usbip_protocol.html) | Background for remote USB transport | Kernel module files alone do not prove working device attachment, reset, flashing, or recovery |
| [VirtualHere Linux client](https://www.virtualhere.com/usb_client_software) and [server](https://www.virtualhere.com/usb_server_software) | Alternative noted by the remote USB guide | Untested with our board; licensing/device limits need checking before a purchase decision |

Use [bench](../bench.md) for the recorded inventory and firmware prerequisites,
[experiments](../experiments.md) for held-out measurement rules, and
[remote USB](../remote-usb.md) for the actual acceptance trial. The
[application plan](../plan/plan.md) distinguishes working ingestion from pending
hardware and sensing work.

Further research should answer a concrete open question from that plan. Record the
source revision/date, applicable hardware and conditions, reproducible evidence,
and the resulting decision. Inspect active upstream/local code before selecting a
reuse path; do not infer implementation authority from a paper or roadmap entry.
