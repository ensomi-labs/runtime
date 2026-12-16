#!/usr/bin/env python3
"""Conservative no-KleidiAI/no-SME policy gate; NOT a general CPU compatibility proof.
Guards against the removed kernels. The Android app carries the same file; change both together.
Usage: python3 check-no-kleidiai.py /path/to/llvm/bin libensomi_runtime_ffi.so
Exit 0: no forbidden evidence; 1: forbidden evidence; 2: invalid input/tool failure.
Does not modify the input or create/delete temporary files.
"""
import collections, hashlib, pathlib, re, subprocess, sys, threading

STRING_RE = re.compile(
    rb'(?:[^\x00-\x1f\x7f-\xff]*kleidiai-src[^\x00-\x1f\x7f-\xff]*|kai_(?:run|kernel|get)_[A-Za-z0-9_]+)')
TEXT_SECTION_RE = re.compile(r'\s\.text\s+PROGBITS\b.*\bAX\b')
LINE_BYTES_RE = re.compile(rb'^\s*[0-9a-f]+:\s+[0-9a-f]{8}\s+\S+', re.M)
LINE_RE = re.compile(r'\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(\S+)(.*)')
FORBIDDEN_MNEMONICS = frozenset({'smstart','smstop','rdsvl','addsvl','addspl','cntsb','cntsh','cntsw','cntsd'})
SME_OPERAND_RE = re.compile(r'\b(?:za(?:\d+[hv]?)?|zt0|pn(?:[89]|1[0-5]))(?:\b|\.)')
SYSREG_OPERAND_RE = re.compile(r'\b(?:SVCR|SMCR_EL\d|TPIDR2_EL0)\b', re.I)

# Exact-case prefixes cover every FORBIDDEN_MNEMONICS entry and SME_OPERAND_RE token;
# lowercase prefixes cover SYSREG_OPERAND_RE (re.I). Every matching line is verified with
# the full regexes below, so the prefilter cannot change results.
EXACT_NEEDLES = (b'smst', b'rdsvl', b'adds', b'cnts', b'za', b'zt0', b'pn8', b'pn9', b'pn1')
CI_NEEDLES = (b'svcr', b'smcr_el', b'tpidr2_el0')

def scan_chunk(chunk, has_instructions, counts, hits):
    if not has_instructions and LINE_BYTES_RE.search(chunk):
        has_instructions = True
    spans = set()
    for hay, needles in ((chunk, EXACT_NEEDLES), (chunk.lower(), CI_NEEDLES)):
        for needle in needles:
            start = 0
            while True:
                pos = hay.find(needle, start)
                if pos == -1:
                    break
                nl = chunk.rfind(b'\n', start, pos)
                ls = start if nl == -1 else nl + 1
                le = chunk.find(b'\n', pos)
                if le == -1:
                    le = len(chunk)
                spans.add((ls, le))
                start = le + 1
    for ls, le in sorted(spans):
        raw_line = chunk[ls:le]
        if raw_line.endswith(b'\r'):
            raw_line = raw_line[:-1]
        line = raw_line.decode('utf-8')
        m = LINE_RE.match(line)
        if not m:
            continue
        mnemonic, operands = m[3], m[4].split('//', 1)[0]
        # Streaming control, streaming vector length, matrix state, predicate-as-counter.
        forbidden = mnemonic in FORBIDDEN_MNEMONICS
        if not forbidden:
            forbidden = bool(SME_OPERAND_RE.search(operands) or SYSREG_OPERAND_RE.search(operands))
        if forbidden:
            counts[mnemonic] += 1
            hits.append(line.strip())
    return has_instructions

def main():
    if len(sys.argv) != 3:
        raise ValueError(__doc__)
    llvm, so = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    data = so.read_bytes()
    if len(data) < 64 or data[:6] != b'\x7fELF\x02\x01' or int.from_bytes(data[18:20], 'little') != 183:
        raise ValueError('expected ELF64 little-endian AArch64 input')
    cmd = [str(llvm/'llvm-objdump'), '-d', '--mattr=+sme,+sme2', str(so)]
    # Start disassembly immediately so string/hash/section checks and chunk scanning overlap with llvm-objdump.
    dis = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stderr_box = []
    err_thread = threading.Thread(target=lambda: stderr_box.append(dis.stderr.read()), daemon=True)
    err_thread.start()
    try:
        # Validate executable section presence; objdump on a non-code ELF must not silently pass.
        sections = subprocess.run([str(llvm/'llvm-readelf'), '-SW', str(so)], capture_output=True, text=True, check=True)
        if not TEXT_SECTION_RE.search(sections.stdout):
            raise ValueError('missing executable .text section')
        digest = hashlib.sha256(data).hexdigest()
        # Deliberately do not reject the harmless UseKleidiAI(false) stub name.
        # Match source paths and real kernel API prefixes, also present in the stripped positive control.
        string_hits = sorted(set(m.group().decode('ascii') for m in STRING_RE.finditer(data)))
        counts = collections.Counter(); hits = []; has_instructions = False
        tail = b''
        while True:
            raw = dis.stdout.read(4 * 1024 * 1024)
            if not raw:
                break
            buf = tail + raw
            cut = buf.rfind(b'\n')
            if cut == -1:
                tail = buf
                continue
            has_instructions = scan_chunk(buf[:cut], has_instructions, counts, hits)
            tail = buf[cut + 1:]
        if tail:
            has_instructions = scan_chunk(tail, has_instructions, counts, hits)
        err_thread.join()
        stderr_text = (stderr_box[0] if stderr_box else b'').decode('utf-8', 'replace')
        rc = dis.wait()
        if rc != 0:
            raise subprocess.CalledProcessError(rc, cmd, stderr=stderr_text)
    finally:
        if dis.poll() is None:
            dis.kill()
            dis.wait()
        dis.stdout.close()
        dis.stderr.close()
    if stderr_text.strip():
        raise ValueError('disassembler diagnostic: '+stderr_text)
    if not has_instructions:
        raise ValueError('no decoded instruction lines')
    print('input='+str(so))
    print('sha256='+digest)
    print('command='+' '.join(cmd))
    print('kernel_strings='+str(len(string_hits)))
    print('forbidden_instruction_lines='+str(len(hits))+' mnemonics='+str(dict(counts)))
    for line in string_hits[:3]+hits[:8]:
        print('evidence: '+line)
    bad = bool(string_hits or hits)
    print('FAIL: removed-kernel/SME policy evidence present' if bad else 'PASS: no removed-kernel/SME policy evidence found')
    return 1 if bad else 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print('ERROR (fail closed): '+str(e), file=sys.stderr)
        sys.exit(2)
