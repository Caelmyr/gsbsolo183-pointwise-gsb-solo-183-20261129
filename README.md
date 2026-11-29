# ShimFolio

ShimFolio reads photographs of discrete orthographic and upper-tier scan receipts. The illuminated indicators are direct count marks from the instrument. The workbench does not infer shim thickness from the brightness of a material surface.

Open H-3 or import same-grid images. In **Orthographic strip ledger**, select the receipt rectangle and use the six fixed original strip addresses. Save the actual detector geometry. In **Top tier witness**, choose another capture and select the actual saved orthographic strips. The old report shows the observed number of lit marks and unknown marks on each of the two independent upper-tier receipts. **Native receipt row** reads the original light and detector support along one fixed scan line.

The independent panel tools save and recheck a patch, compare bands, list actual printed spot groups and fixed colour cells, or review a same-grid pair. The workbench includes original snapshots, data layers, report archive exchange and ordinary verification.

H-3 is a procedural fixture. Existing reports do not infer a 3D layout from the independent counts. Start with `docker compose up -d`, then open `http://127.0.0.1:8261`. The common intake, photometry and archive workbench is reused. The receipt checks are specific to ShimFolio.

## Receipt panel repeat · sliding stage ledger

The **Receipt panel repeat** tab keeps repeatable sliding-tile stage work orders ("slide board" cabinets) alongside the existing receipts, without changing any legacy capture, result or review record.

A cabinet card describes the physical board: one seat per tile plus exactly one empty seat, two inlets and two inner ends joined by parallel single-tile shunt lanes, one bridge between the inlets, and optional side sidings that can be open or closed. Each seat records its nameplate lit codes (the empty seat is fully dark, unphotographed cells stay unknown) and the gate-lamp home position. Only lit, bidirectional runs drawn from the original cabinet photograph are used.

The work order holds the original tile set, the photographed starting facing and the scene list. **Plan performances** searches every legal push — one tile at a time, along one open run, into the single empty seat, with the cover never lifted — for performances that return the empty seat to its starting seat. It ranks bills by the number of fully completed scenes, so you can switch between equally complete but genuinely different bills, see every push and the final facing, then use **Save finding** to store the adopted push sequence, layout and promised scenes. **Verify finding** is only accepted when the saved sequence independently replays as legal, returns the empty seat and delivers every promised scene; otherwise the finding stays pending or is rejected.

Repair intake attaches independent re-photographs to the work order's own repair dropdown. Each return is checked in order: first whether a physical arrangement on this cabinet explains every photographed nameplate and gate-lamp reading (a duplicate or foreign tile is a *photo conflict*, an unexplainable reading is *rejected*), then whether each compatible arrangement follows from the original starting facing by legal pushes with the empty seat returning home, and finally whether it delivers every promised scene. A cover-open replacement may put tiles back directly, but an inventory that only confirms the same original tile set and one empty seat is recorded as *pending* and never counts as legal slide evidence.
