# Save Fix

Always built, no setting. `tools/features/save_fix.py`, `src/m4/save_fix.s`, `tests/test_save_fix.py`.

## The fault [verified offline: tests/test_save_fix.py; on unit, 2026-12]

Before every save (HX Edit's Save and Save As, editor commands 0x45..0x47, and the unit's own save) the stock 0x28de3924 copies the live value of each of the current snapshot's controllers into the snapshot's record: a block parameter's through 0x28e0477c (call at 0x28de3b3c, result at sp + 0x18), a setting's through 0x28e1f844 (call at 0x28de39f6, result at sp + 0x30) and the conversion 0x28e0f9d4 after it.

Both reads have returns that write nothing: 0x28e0477c when it cannot resolve the parameter or the model is not ready, 0x28e1f844 for an ID it does not keep. 0x28de3924 stores the result anyway, so the record takes whatever the stack held. The value writer 0x28de90f0 writes nothing for a type it does not know, and the snapshot writer does not check, so that controller's 0x93 array holds two items instead of three and every byte after it moves by one. The preset is one byte short and neither HX Edit nor the unit can read it back.

On an HX Stomp with stock 3.80, HX Edit's Save on a preset with two NAM blocks came back one byte short in 8 of 9 saves. The unit's own save runs the same code and only avoids it when the stack happens to hold a zero.

## The fix

Two `chain_bl` before-handlers set the read's result to nil (type 0) before the call. A successful read overwrites it; a failed one leaves nil, which the writer knows. This is what the stock save already wrote whenever its stack held a zero.

The two calls are found by the instructions around them, with the distance between them checked, so a unit whose code is the same gets the fix without new addresses. On the HX Stomp the finds must be the addresses above (an assert). Where the code differs (the XL has not been checked against an image) the build prints a note and leaves the fix out.

With the fix, 10 of 10 HX Edit saves of the same preset were complete (installed build, HX Stomp), against 8 of 9 short on stock; Fisher's exact test, one-sided, p = 1.2·10⁻⁴.
