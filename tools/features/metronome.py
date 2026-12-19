"""Metronome: how the Metronome block (tools/patch_click.py, HX_CLICK=1) looks and assigns. Listed under Volume/Pan, it takes that
category's teal pictures in the signal flow, lit when on, dim when off, and its block category is Metronome, with Icon_Tempo. Added from
the browser, it stays off FS5, where a Volume/Pan block goes for an expression pedal's toe switch.

It is created off, as the stock 3 Note Generator is: the block constructor and the add-block command each test the model's name
index against a list of names; a listed model is created off (the 3 Note Generator's group with bypassMode 3, the other with 0),
and the command then leaves its on/off alone. After each list a test of this module's sends the Metronome's name to the 3 Note
Generator's group, and tools/patch_click.py writes the name over NO_NAME once the model is in Entry 3; with NO_NAME, which no
model has, every block goes on as stock. On the HX Stomp it also loads off, and snapshots leave it alone, through blocks_off.py."""
import struct
import types

import image_store
import patch_amp as pa
import patch_menu as pm

FLAG = 'HX_CLICK'
WEB = 'dsp'
XL_PORTED = True

# A model without Entry 3 meta 'category' is block category 0x19, Unknown, otherwise only app, harness and mic models
CATEGORIES, METRONOME = 0x28e2815c, 0x19    # 0x2c-byte records {name[0x11], short[0xb], colour, dim colour, icon, icon off}
UNKNOWN_STOCK = bytes.fromhex('556e6b6f776e0000000000000000000000556e6b6f776e00000000008080800080808000de000000de000000')
NAME = b'Metronome'                 # tools/patch_click.py DISPLAY
COLOURS = (0x3cceb5, 0x21665d)      # Volume, Send, Return and FX Loop's
ICON_OFF_DIMMED = 0.39              # Icon_Tempo has no off picture: dimmed as the strip icons are

# A block added from the browser to a slot with no assignment: by its browser category, a Wah or Volume/Pan block goes on FS5, a toe
# switch's, Volume/Pan's on and Wah's off. The Metronome is no pedal's: the switch on the category reads it as a plain effect.
ADD_SWITCH, ADD_SWITCH_STOCK = 0x28d952d0, bytes.fromhex('9df8 2830')     # ldrb.w r3, [sp, #0x28]

# The footswitch assign (0x28dd8478) clears instead of assigning a block whose block category is None or Unknown: give it Volume's
ASSIGN_CATEGORY, BLOCK_CATEGORY = 0x28dd84d8, 0x28e0f064
# (block category, on) -> a footswitch's LED colour, for categories 4..0x16 only, so the Metronome's would be the default white
LED_COLOUR, LED_COLOUR_STOCK = 0x28db7e1c, bytes.fromhex('0438 1228')     # subs r0, #4; cmp r0, #0x12
STOMP = types.SimpleNamespace(add_switch=ADD_SWITCH, categories=CATEGORIES,
                              assign=ASSIGN_CATEGORY, block_category=BLOCK_CATEGORY, led_colour=LED_COLOUR)
# The XL Stomp tile painter 0x28dcbe54 indexes 0x18-record tables (4-switch, 6-switch pictures; text colours) by this getter's category
TILE_CATEGORY, TILE_CALLS, TILE_TABLES, TILE_RECORDS = 0x28e15514, (0x28dcc14a, 0x28dcc1e8), (0x28e411f4, 0x28e412b4, 0x28e41374), 0x18
XL = types.SimpleNamespace(
    add_switch=0x28d97da2, categories=0x28e2e5a8, assign=0x28de06c0,
    block_category=0x28e1548c, led_colour=0x28dbaf14, tile_category=TILE_CATEGORY, tile_calls=TILE_CALLS)


def metronome_inc(profile=STOMP):
    xl = profile is XL
    return (f'.equ BLOCK_CATEGORY, {profile.block_category | 1:#x}\n.equ METRONOME_XL, {int(xl)}\n'
            f'.equ TILE_CATEGORY, {TILE_CATEGORY | 1 if xl else 0:#x}\n')

# The two created-off lists end with `movw r2, #0x8a8; cmp r3, r2; beq` (r3 the name index); the code after each makes the block on.
NO_NAME = 0xffff
LIST_END = bytes.fromhex('40f6a802 9342')
# (the list's last test, the on code a hook takes and its stock bytes, where a listed name goes and its stock bytes)
CREATED_OFF = (
    (0x28dfc6a4, 0x28dfc6ae, bytes.fromhex('336a 0022'),            # the constructor: ldr r3, [r6, #0x20]; movs r2, #0
     0x28dfc6b8, bytes.fromhex('336a 0322 23f0 0103')),              # the same, bypassMode 3 and bit 0 cleared: off
    (0x28dfd23a, 0x28dfd242, bytes.fromhex('227d 2846'),            # the add command: ldrb r2, [r4, #0x14]; mov r0, r5
     0x28dfd180, bytes.fromhex('0bb0 f0bd')))                        # its return, the command's on/off not applied

XL_CREATED_OFF = (
    (0x28e027c8, 0x28e027d2, bytes.fromhex('336a 0022'),
     0x28e027dc, bytes.fromhex('336a 0322 23f0 0103')),
    (0x28e0335e, 0x28e03366, bytes.fromhex('227d 2846'),
     0x28e032a4, bytes.fromhex('0bb0 f0bd')))


def created_off(at, stock, off, name=NO_NAME):
    """The code of a created-off hook at at: a block whose model's name index (r3) is name goes to off, any other to stock. Each
    site's code sets r2 after it, as after the list's own tests."""
    a = pm.Asm(at)
    a.raw(pa._encode_thumb_movw(2, name) + bytes.fromhex('9342'))       # movw r2, #name; cmp r3, r2
    a.b16('ne', 'on')
    a.bw(off)
    a.label('on')
    a.bw(stock)
    return a.bytes()


def apply(p):
    profile = XL if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base else STOMP
    m = p.module('src/m4/metronome.s', inc={'metronome.inc': metronome_inc(profile)})
    p.expect(profile.add_switch, ADD_SWITCH_STOCK, "a block add's browser category load")
    p.put(profile.add_switch, pm.bl(profile.add_switch, m['metronome_add_cat']), "a block add's browser category load")
    p.own_call(profile.assign, profile.block_category, "the footswitch assign's block category", m['metronome_assign_cat'])
    hook = p.own_entry(profile.led_colour, LED_COLOUR_STOCK, "the footswitch LED's colour lookup")
    a = pm.Asm(p.next())
    a.movw_movt(12, hook.stock | 1)
    a.bw(m['metronome_led_colour'])
    hook.to(p.add(a.bytes()))
    for site in getattr(profile, 'tile_calls', ()):
        p.own_call(site, profile.tile_category, "the Stomp tile's block category", m['metronome_tile_cat'])
    for last, site, stock, off, off_stock in CREATED_OFF if profile is STOMP else XL_CREATED_OFF:
        what = f'the created-off test after the list at {last:#x}'
        p.expect(last, LIST_END, f'the last name test of the list before {site:#x}')
        p.expect(off, off_stock, f'where a listed name goes from {last:#x}')
        hook = p.own_entry(site, stock, what)
        hook.to(p.add(created_off(p.next(), hook.stock, off)))

    e7, e8 = p.entry(7), p.entry(8)
    icon = pm.ICONS['Icon_Tempo']
    im = image_store.image_at(e7.data, e8.data, icon)
    off = p.add_image(icon, im.width, im.height, image_store.scaled(e8.read(im.offset, im.length), ICON_OFF_DIMMED))
    rec = profile.categories + 0x2c * METRONOME
    p.expect(rec, UNKNOWN_STOCK, 'the Unknown block category')
    p.put(rec, NAME.ljust(0x11, b'\0') + NAME.ljust(0xb, b'\0') + struct.pack('<4I', *COLOURS, icon, off),
          'the Unknown block category, as Metronome')
