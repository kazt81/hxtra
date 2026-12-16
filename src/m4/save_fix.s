@ save_fix.s - a save no longer writes a preset that is one byte short. Before a save stores a preset (HX Edit's Save and Save As,
@ and the unit's own), the stock code copies the live value of each of the current snapshot's controllers into its record, through a
@ read that can fail without writing its result; the record then takes whatever the stack held, and a type the value writer does
@ not know is written as nothing, so the preset comes back short by a byte and cannot be read. These run before the two reads
@ (tools/features/save_fix.py hooks them) and set their result to nil, which a failed read then leaves.
.syntax unified
.thumb

.thumb_func
.global save_fix_value
save_fix_value:                     @ before the read of a block parameter's value (model, block, param, &out {u8 type, u32})
    movs r0, #0
    str r0, [r3]                    @ out is on the caller's stack, word-aligned (sp + 0x18); type 0 is nil
    strb r0, [r3, #4]
    bx lr

.thumb_func
.global save_fix_setting
save_fix_setting:                   @ before the read of a setting (id, &value {u8 type, pad, u32})
    movs r0, #0
    str r0, [r1]                    @ type 0: the conversion after it then gives nil
    str r0, [r1, #4]
    bx lr
