"""Keep the shop's transaction keys independent of its localized display names."""
import struct


def instruction(opcode, token):
    return bytes([opcode]) + struct.pack("<I", token)


def patch_shop(plan, code_start):
    """Patch shop methods in place and return one ldstr for the caller's #US allocator."""
    def replace(token, offset, old, new):
        pos = code_start(token) + offset
        if plan.source[pos:pos + len(old)] != old or len(new) > len(old):
            raise ValueError(f"Unexpected shop code at {token:08x}:{offset:04x}")
        plan.write(pos, new.ljust(len(old), b"\x00"))  # IL nop

    ldfld = lambda token: instruction(0x7b, token)
    static = lambda token: instruction(0x7e, token)
    call = lambda token: instruction(0x28, token)
    virtual = lambda token: instruction(0x6f, token)

    # All merchandise rows already have an invariant numeric catalog ID in the
    # split shop list (local 0, indexed by local 6). Store the unmodified string
    # on the instantiated row, as vanilla does on the independent tavern path.
    # Vector3.one gives exactly the previous scale while freeing 15 IL bytes.
    set_scale = virtual(0x0a000560)
    old_scale = bytes.fromhex("22 00 00 80 3f") * 3 + instruction(0x73, 0x0a000033)
    save_catalog_id = bytes.fromhex("11 07 06 11 06 9a") + virtual(0x0a00040e)
    replace(0x06001456, 0x0331, old_scale + set_scale,
            call(0x0a0000c6) + set_scale + save_catalog_id)

    # TryToBuy still receives the clicked row's list position in argument 2
    # and its display string in argument 1. Match the catalog ID to the loop
    # index. Ranged weapons live at 1000 + index. This also distinguishes two
    # items with identical Chinese names, even from different weapon classes.
    clicked_id = (b"\x02" + ldfld(0x0400156c) + b"\x04" + virtual(0x0a0009d4)
                  + virtual(0x0a00012c) + call(0x0a00078c))
    equals_id = bytes.fromhex("fe 01")
    equals_label = b"\x03" + call(0x0a00009f)
    weapon_tables = static(0x04001076) + ldfld(0x0400107e)
    weapon_name = virtual(0x0a0007f2) + ldfld(0x04001796) + equals_label
    replace(0x0600145b, 0x005a,
            weapon_tables + ldfld(0x04001131) + b"\x06" + weapon_name,
            clicked_id + b"\x06" + equals_id)
    replace(0x0600145b, 0x02a8,
            weapon_tables + ldfld(0x04001132) + b"\x08" + weapon_name,
            clicked_id + b"\x08" + bytes.fromhex("20 e8 03 00 00 58") + equals_id)
    replace(0x0600145b, 0x0513,
            static(0x04001076) + ldfld(0x0400108d) + bytes.fromhex("11 04")
            + virtual(0x0a00077e) + ldfld(0x040016b0) + equals_label,
            clicked_id + bytes.fromhex("11 04") + equals_id)

    # Sell entries use the inventory slot, not the rendered name, to transact.
    # Format the localized name inside the original opening and closing color.
    replace(0x06001457, 0x042d, instruction(0x72, 0x7001a5ea) + call(0x0a0000a0),
            call(0x060011f8) + call(0x0a00078d))

    # Tavern rows show two character traits. Build both lines before assigning
    # the label, instead of writing the first and immediately reading it back.
    # A null trait skips the lookup and String.Concat renders the empty line.
    desc = bytes.fromhex("11 04") + ldfld(0x04001556)
    stats = (static(0x04001076) + ldfld(0x0400107a) + ldfld(0x040014cd)
             + b"\x08" + virtual(0x0a000777) + ldfld(0x040012ee))
    first = stats + ldfld(0x040015f0)
    second = stats + ldfld(0x040015f1)
    set_text = virtual(0x06000e3b)
    newline = instruction(0x72, 0x7000326d)
    concat = call(0x0a0000a0)
    localize = bytes.fromhex("25 2c 05") + call(0x060011f8)
    old = (desc + first + set_text + desc + b"\x25" + virtual(0x06000e3a)
           + newline + second + concat + set_text)
    new = desc + first + localize + newline + second + localize + concat + set_text
    for method, offset in ((0x06001456, 0x0257), (0x06001457, 0x0251)):
        replace(method, offset, old, new)
    return [["06001457", "040d", "[FF8888]", "[FF8888]{0}[-]"]]
