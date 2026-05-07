#!/usr/bin/env python3
"""
Binary BFLYT font size patcher for Layout.pack.
Preserves inner SARC structures exactly - only modifies FontSize float values.
Rebuilds outer Layout.pack SARC with correct alignment.
"""
import sys, struct, os
sys.path.insert(0, '/tmp/oead_build')
import oead

# ============================================================================
# CONFIGURATION
# ============================================================================
SCALE_X = 0.78   # Horizontal scale (width is nearly correct at 0.78)
SCALE_Y = 0.98   # Vertical scale (needs to be taller than X)
FONT_NAMES_TO_PATCH = {'GambitMain', 'GambitL'}
LAYOUT_PACK_BAK = '/home/judas/Documents/Gambit/Layout.pack.bak'
LAYOUT_PACK_OUT = '/home/judas/Documents/Gambit/Layout.pack'
FILE_ALIGNMENT = 0x100

# ============================================================================
# SARC PARSING
# ============================================================================
def parse_sarc(data, endian='>'):
    assert data[0:4] == b'SARC', f"Not SARC: {data[0:4]}"
    hdr_size = struct.unpack(f'{endian}H', data[4:6])[0]
    bom = struct.unpack('>H', data[6:8])[0]
    if bom == 0xFFFE:
        endian = '<'
    data_offset = struct.unpack(f'{endian}I', data[12:16])[0]
    sfat_off = hdr_size
    assert data[sfat_off:sfat_off+4] == b'SFAT'
    sfat_hdr_size = struct.unpack(f'{endian}H', data[sfat_off+4:sfat_off+6])[0]
    node_count = struct.unpack(f'{endian}H', data[sfat_off+6:sfat_off+8])[0]
    node_off = sfat_off + sfat_hdr_size
    sfnt_off = node_off + node_count * 16
    assert data[sfnt_off:sfnt_off+4] == b'SFNT'
    sfnt_hdr_size = struct.unpack(f'{endian}H', data[sfnt_off+4:sfnt_off+6])[0]
    str_base = sfnt_off + sfnt_hdr_size
    entries = []
    for i in range(node_count):
        off = node_off + i * 16
        name_attrs = struct.unpack(f'{endian}I', data[off+4:off+8])[0]
        d_start = struct.unpack(f'{endian}I', data[off+8:off+12])[0]
        d_end = struct.unpack(f'{endian}I', data[off+12:off+16])[0]
        has_name = (name_attrs >> 24) == 0x01
        name = ''
        if has_name:
            name_idx = (name_attrs & 0x00FFFFFF) * 4
            ns = str_base + name_idx
            ne = data.index(0, ns)
            name = data[ns:ne].decode('ascii')
        entries.append({'name': name, 'abs_offset': data_offset + d_start, 'size': d_end - d_start})
    return entries, data_offset, endian

# ============================================================================
# BFLYT PATCHING
# ============================================================================
def parse_fnl1(section_data, endian='>'):
    num_fonts = struct.unpack(f'{endian}H', section_data[0:2])[0]
    fonts = []
    for i in range(num_fonts):
        off = struct.unpack(f'{endian}I', section_data[4+i*4:8+i*4])[0]
        start = 4 + off
        end = section_data.index(0, start)
        fonts.append(section_data[start:end].decode('ascii'))
    return fonts

def find_gambit_font_indices(font_names):
    indices = set()
    for i, name in enumerate(font_names):
        base = name.replace('.bffnt', '')
        if base in FONT_NAMES_TO_PATCH:
            indices.add(i)
    return indices

def try_patch_txt1(buf, txt1_data_offset, gambit_indices, endian='>'):
    pane_hdr_size = 76
    txt_specific = txt1_data_offset + pane_hdr_size
    font_index = struct.unpack(f'{endian}H', buf[txt_specific+6:txt_specific+8])[0]
    if font_index not in gambit_indices:
        return False
    fx_off = txt_specific + 28
    fy_off = txt_specific + 32
    old_x = struct.unpack(f'{endian}f', buf[fx_off:fx_off+4])[0]
    old_y = struct.unpack(f'{endian}f', buf[fy_off:fy_off+4])[0]
    new_x = old_x * SCALE_X
    new_y = old_y * SCALE_Y
    struct.pack_into(f'{endian}f', buf, fx_off, new_x)
    struct.pack_into(f'{endian}f', buf, fy_off, new_y)
    return True

def patch_bflyt_in_buffer(buf, bflyt_start, bflyt_size, endian='>'):
    patches = 0
    if buf[bflyt_start:bflyt_start+4] != b'FLYT':
        return 0
    bom = struct.unpack('>H', buf[bflyt_start+4:bflyt_start+6])[0]
    if bom == 0xFFFE:
        endian = '<'
    hdr_size = struct.unpack(f'{endian}H', buf[bflyt_start+6:bflyt_start+8])[0]
    font_names = None
    gambit_indices = set()
    pos = bflyt_start + hdr_size
    end_pos = bflyt_start + bflyt_size
    while pos < end_pos:
        if pos + 8 > end_pos: break
        magic = buf[pos:pos+4]
        sec_size = struct.unpack(f'{endian}I', buf[pos+4:pos+8])[0]
        if sec_size < 8 or pos + sec_size > end_pos: break
        if magic == b'fnl1':
            font_names = parse_fnl1(buf[pos+8:pos+sec_size], endian)
            gambit_indices = find_gambit_font_indices(font_names)
            break
        pos += sec_size
    if not gambit_indices:
        return 0
    pos = bflyt_start + hdr_size
    while pos < end_pos:
        if pos + 8 > end_pos: break
        magic = buf[pos:pos+4]
        sec_size = struct.unpack(f'{endian}I', buf[pos+4:pos+8])[0]
        if sec_size < 8 or pos + sec_size > end_pos: break
        if magic == b'txt1':
            if try_patch_txt1(buf, pos+8, gambit_indices, endian):
                patches += 1
        elif magic == b'prt1':
            prt1_data = pos + 8
            pane_hdr_size = 76
            if prt1_data + pane_hdr_size + 12 <= pos + sec_size:
                num_props = struct.unpack(f'{endian}I', buf[prt1_data+pane_hdr_size:prt1_data+pane_hdr_size+4])[0]
                props_start = prt1_data + pane_hdr_size + 12
                for pi in range(num_props):
                    prop_off = props_start + pi * 40
                    if prop_off + 32 > pos + sec_size: break
                    pane_offset = struct.unpack(f'{endian}I', buf[prop_off+28:prop_off+32])[0]
                    if pane_offset == 0: continue
                    embedded_pos = pos + pane_offset
                    if embedded_pos + 8 > pos + sec_size: continue
                    if buf[embedded_pos:embedded_pos+4] == b'txt1':
                        if try_patch_txt1(buf, embedded_pos+8, gambit_indices, endian):
                            patches += 1
        pos += sec_size
    return patches

# ============================================================================
# SARC BUILDING
# ============================================================================
def sarc_name_hash(name, mult=0x65):
    result = 0
    for c in name:
        result = result * mult + ord(c)
        result &= 0xFFFFFFFF
    return result

def build_sarc(files, endian='>'):
    files_sorted = sorted(files, key=lambda f: sarc_name_hash(f[0]))
    node_count = len(files_sorted)
    str_entries = []
    str_pos = 0
    for name, data in files_sorted:
        str_entries.append(str_pos)
        padded_len = (len(name.encode('ascii')) + 1 + 3) & ~3
        str_pos += padded_len
    header_total = 20 + 12 + node_count * 16 + 8 + str_pos
    data_start = (header_total + FILE_ALIGNMENT - 1) & ~(FILE_ALIGNMENT - 1)
    file_positions = []
    cur_pos = 0
    for i, (name, data) in enumerate(files_sorted):
        if i > 0:
            cur_pos = (cur_pos + FILE_ALIGNMENT - 1) & ~(FILE_ALIGNMENT - 1)
        file_positions.append(cur_pos)
        cur_pos += len(data)
    total_file_size = data_start + cur_pos
    out = bytearray(total_file_size)
    out[0:4] = b'SARC'
    struct.pack_into(f'{endian}H', out, 4, 0x14)
    out[6:8] = b'\xFE\xFF'
    struct.pack_into(f'{endian}I', out, 8, total_file_size)
    struct.pack_into(f'{endian}I', out, 12, data_start)
    struct.pack_into(f'{endian}H', out, 16, 0x0100)
    struct.pack_into(f'{endian}H', out, 18, 0x0000)
    off = 20
    out[off:off+4] = b'SFAT'
    struct.pack_into(f'{endian}H', out, off+4, 0x0C)
    struct.pack_into(f'{endian}H', out, off+6, node_count)
    struct.pack_into(f'{endian}I', out, off+8, 0x65)
    node_base = off + 12
    for i, (name, data) in enumerate(files_sorted):
        n = node_base + i * 16
        struct.pack_into(f'{endian}I', out, n, sarc_name_hash(name))
        struct.pack_into(f'{endian}I', out, n+4, 0x01000000 | (str_entries[i] // 4))
        struct.pack_into(f'{endian}I', out, n+8, file_positions[i])
        struct.pack_into(f'{endian}I', out, n+12, file_positions[i] + len(data))
    sfnt_off = node_base + node_count * 16
    out[sfnt_off:sfnt_off+4] = b'SFNT'
    struct.pack_into(f'{endian}H', out, sfnt_off+4, 0x08)
    sb = sfnt_off + 8
    for i, (name, data) in enumerate(files_sorted):
        s = sb + str_entries[i]
        nb = name.encode('ascii') + b'\x00'
        out[s:s+len(nb)] = nb
    for i, (name, data) in enumerate(files_sorted):
        p = data_start + file_positions[i]
        out[p:p+len(data)] = data
    return bytes(out)

# ============================================================================
# MAIN
# ============================================================================
def process_szs(szs_data):
    decompressed = bytearray(oead.yaz0.decompress(bytes(szs_data)))
    inner_entries, inner_data_offset, inner_endian = parse_sarc(bytes(decompressed))
    total_patches = 0
    for entry in inner_entries:
        if not entry['name'].endswith('.arc'): continue
        arc_start = entry['abs_offset']
        arc_data = bytes(decompressed[arc_start:arc_start+entry['size']])
        if arc_data[:4] != b'SARC': continue
        arc_entries, arc_data_offset, arc_endian = parse_sarc(arc_data)
        for arc_entry in arc_entries:
            if not arc_entry['name'].endswith('.bflyt'): continue
            bflyt_abs = arc_start + arc_entry['abs_offset']
            total_patches += patch_bflyt_in_buffer(decompressed, bflyt_abs, arc_entry['size'])
    if total_patches == 0:
        return bytes(szs_data), 0
    orig_alignment = struct.unpack('>I', szs_data[8:12])[0]
    new_compressed = bytearray(oead.yaz0.compress(bytes(decompressed)))
    struct.pack_into('>I', new_compressed, 8, orig_alignment)
    return bytes(new_compressed), total_patches

def main():
    print(f"=== BFLYT Font Size Patcher ===")
    print(f"Scale X: {SCALE_X}, Scale Y: {SCALE_Y}")
    print(f"Target fonts: {FONT_NAMES_TO_PATCH}")
    print()
    with open(LAYOUT_PACK_BAK, 'rb') as f:
        orig_data = f.read()
    print(f"Read Layout.pack.bak: {len(orig_data)} bytes")
    entries, data_offset, endian = parse_sarc(orig_data)
    print(f"Found {len(entries)} files in Layout.pack")
    new_files = []
    total_patches = 0
    patched_layouts = 0
    for i, entry in enumerate(entries):
        name = entry['name']
        file_data = orig_data[entry['abs_offset']:entry['abs_offset']+entry['size']]
        if name.endswith('.szs'):
            try:
                new_data, patches = process_szs(file_data)
                if patches > 0:
                    total_patches += patches
                    patched_layouts += 1
                new_files.append((name, new_data))
            except Exception as e:
                print(f"  ERROR in {name}: {e}")
                new_files.append((name, file_data))
        else:
            new_files.append((name, file_data))
        if (i+1) % 50 == 0:
            print(f"  Processed {i+1}/{len(entries)} files... ({total_patches} patches so far)")
    print(f"\nTotal: {total_patches} patches across {patched_layouts} layouts")
    print("Building new Layout.pack...")
    new_pack = build_sarc(new_files, endian)
    with open(LAYOUT_PACK_OUT, 'wb') as f:
        f.write(new_pack)
    print(f"Wrote Layout.pack: {len(new_pack)} bytes (was {len(orig_data)})")
    print(f"Size delta: {len(new_pack) - len(orig_data):+d} bytes")

if __name__ == '__main__':
    main()
