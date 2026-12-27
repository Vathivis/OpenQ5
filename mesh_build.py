from pathlib import Path
import subprocess as sp,sys,struct,hashlib,zipfile,io,json,re
from elftools.elf.elffile import ELFFile
def zig(tool,*args):
	sp.run([sys.executable,'-m','ziglang',tool,*args],check=True)
def compilefile(src,dest,label="offline",*,grid10=False,community=False):
	arch=['--target=thumbv7em-none-eabihf','-mcpu=cortex-m4','-mfloat-abi=hard','-mfpu=fpv4-sp-d16','-DF407'] if label=='F407' else ['--target=thumbv7m-none-eabi','-mcpu=cortex-m3','-mfloat-abi=soft']
	if grid10: arch.append('-DGRID10')
	if community: arch.extend(['-DCOMMUNITY','-fomit-frame-pointer'])
	zig('clang',*arch,'-mthumb','-Oz','-ffreestanding','-fno-builtin','-fno-common','-ffunction-sections','-fdata-sections','-fno-unwind-tables','-fno-asynchronous-unwind-tables','-fno-stack-protector','-Wall','-Werror','-DBUILD_ID="'+label+'"','-c',src,'-o',dest)
source = [
	('Q5.zip','a0c1e2858707c84b01eae83b5e3d8a78096fc50ae96ce39f51268cda07c162fc',-0x7c,'F103'),
	('Q5.zip','a09dece7d0fd78fee9f91227cb8425e4a80c583388fcd41ca8a63ef475d2fab8',0,'F407')
]
# F103 offsets use the original reference layout and the -0x7c build correction.
ranges=[
	(0x11c4c,0x11c50,'list_call'),
	(0x11c5c,0x11c60,'reset_call'),
	(0x19678,0x197ba,'adjust check sample_at coord'),
	(0x197be,0x197c2,'begin'),
	(0x19d54,0x19d56,'frame'),
	(0x19e72,0x19eac,'probes'),
	(0x19eac,0x19ef6,'hardware'),
	(0x1a010,0x1a012,'failed_move'),
	(0x1a040,0x1a042,'failed_frame'),
	(0x1a06c,0x1a4b6,'capture about preflight lookup report ready valid storemap finish list clear'),
	(0x1a51e,0x1a520,'normal_frame'),
	(0x1a5d6,0x1a5da,'select_map'),
	(0x1a720,0x1a860,'point interpolate put'),
	(0x53da2,0x53da6,'about_call')
]
base=0x08007000
fixed={'write_nv':0xf8c4,'read_nv':0xf480}
functions={'__aeabi_i2f':0x24f40,'__aeabi_fmul':0x1ab6c,'__aeabi_f2iz':0x1acc8,'output':0x23468,'prefix':0x23790,'suffix':0x23724,
	'survey':0x19d50,'motion':0x19ef6,'fail':0x1a032,'probe_end':0x340c6,'restore':0x34dec,'activate':0x1a4b6,'original_lookup':0x1a5da,'fade':0x1a6e0,'legacy_list':0x1a86c}
f4base=0x08008000
ranges4=[
	(0x148ca,0x148ce,'list_call'),
	(0x148e0,0x148e4,'reset_call'),
	(0x14958,0x1495c,'begin'),
	(0x19f9c,0x19f9e,'frame'),
	(0x1a004,0x1a008,'probes'),
	(0x1a014,0x1a01e,'index9'),
	(0x1a04a,0x1a04e,'capture'),
	(0x1a182,0x1a184,'unframe'),
	(0x1a1ba,0x1a1be,'select_map'),
	(0x1a344,0x1a348,'edit_point'),
	(0x41f54,0x41f58,'about_call'),
	(0x55ab0,0x58000,'preflight')
]
functions4={'write_nv':0x21abe,'read_nv':0x21a92,'output':0x1de6a,'prefix':0x1df3a,'suffix':0x1df12,
	'survey':0x19a62,'convert_steps':0x1a020,'motion':0x1a0cc,'fail':0x1a108,'probe_end':0x27e66,
	'restore':0x28acc,'activate':0x1a178,'original_lookup':0x1a1be,'fade':0x1a2f2,'legacy_list':0x1a488}
def sha(data):
	return hashlib.sha256(data).hexdigest()
def stock(directory,sourceinfo):
	file,expected,d,label=sourceinfo
	target='robin_nano35.bin' if label=='F407' else 'robin_nano.bin'
	with zipfile.ZipFile(directory/file) as z:
		entries=[n for n in z.namelist() if n.split('/')[-1].lower()==target]
		if len(entries)!=1: raise ValueError('Expected one '+target)
		data=z.read(entries[0])
	if sha(data)!=expected: raise ValueError('Unrecognized firmware image')
	return data
def address(i,d):
	return base+i+(d if i>=0x19000 else 0)
def build(directory,info,*,grid10=False,community=False):
	file,expected,d,label=info
	raw=stock(directory,info)
	f4=label=='F407'
	origin=f4base if f4 else base
	address_for=lambda i: origin+i if f4 else address(i,d)
	regions=ranges4 if f4 else ranges
	targets=functions4 if f4 else {**functions, **fixed}
	end=0x73800
	if community:
		import patches
		if info!=source[0] or grid10: raise ValueError('Community patch requires stock F103')
		grid10=True
		Path('build').mkdir(exist_ok=True)
		del targets['legacy_list']
		regions=patches.regions(ranges,d)
		targets.update(patches.FILE_API)
		targets.update({name:off-d for name,off in patches.MENU.items()})
		targets.update({name:off-d for name,off in patches.PROBE.items()})
		targets["level_return"]=patches.COMMAND_EXIT
		end=patches.LIMIT
	elif grid10:
		if info!=source[0]: raise ValueError('GRID10 requires Robin Nano F103')
		Path('build').mkdir(exist_ok=True)
		placement={
			'adjust':'adjust sample_at',
			'capture':'capture about preflight lookup report ready valid storemap finish put check',
			'point':'point interpolate',
		}
		regions=[(lo,hi,placement.get(names.split()[0],names)) for lo,hi,names in ranges]
		# Use the end of the last occupied 2 KiB flash page, as in optimize.py.
		regions.append((0x73418-d,0x73800-d,'logical lookup10 coord list sample9 clear'))
	compilefile("mesh.c","mesh.o",label,grid10=grid10,community=community)
	compilefile("hooks407.S" if f4 else "hooks.S","hooks.o",label,grid10=grid10,community=community)
	if grid10: label=patches.NAME if community else 'build/F103-grid10'
	loc=0x4bc88 if f4 else 0x6926c
	ld=['ENTRY(begin)',f'version_text = {origin+loc:#x};']
	for name,offset in targets.items():
		ld.append(f'{name} = {address_for(offset)|1:#x};')
	ld+=['SECTIONS {']
	slots={}
	for lo,hi,names in regions:
		sec=names.split()[0]
		parts=' '.join('*(.text.'+n+')' for n in names.split())
		# Two read-only strings follow the unconditional return branch.
		if community and sec=='plane_g': parts+=' *(.rodata.check_error .rodata.build)'
		if community and sec=='logical': parts+=' *(.text.*)'
		if sec==('logical' if grid10 else 'capture') and not f4: parts+=' *(.rodata*)'
		if sec=='preflight' and f4: parts+=' *(.text.*) *(.rodata*)'
		a=address_for(lo)
		ld.append(f'.{sec} {a:#x} : {{ {parts} }}')
		slots['.'+sec]=(a,hi-lo)
	ld+=['/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.note*) }','}']
	Path('layout.ld').write_text('\n'.join(ld)+'\n',encoding='utf-8')
	zig('ld.lld','-T','layout.ld','-o',label+'.elf','mesh.o','hooks.o','--fatal-warnings')
	e=ELFFile(io.BytesIO(Path(label+'.elf').read_bytes()))
	out=bytearray(raw)
	spans=[]
	for sec in e.iter_sections():
		if sec.data_size==0 or not sec['sh_flags']&2: continue
		start,capacity=slots.pop(sec.name)
		if sec['sh_addr']!=start or sec.data_size>capacity: raise ValueError((sec.name,sec.data_size,capacity))
		off=start-origin
		if sec['sh_flags']&1 or sec['sh_type']!='SHT_PROGBITS': raise ValueError('Invalid load section')
		if off>len(out):
			if grid10 and off==0x73418 and len(out)==0x73412:
				spans.append(['Flash alignment',hex(len(out)),6,6])
			elif not f4 or off!=0x55ab0 or len(out)!=0x55aa8: raise ValueError('bad flash layout')
			out.extend(b'\xff'*(off-len(out)))
		out[off:off+sec.data_size]=sec.data()
		spans.append([sec.name,hex(off),sec.data_size,capacity])
	if f4 or grid10:
		padding=(-len(out))%8
		out.extend(b'\xff'*padding)
		if padding: spans.append(['Flash alignment',hex(len(out)-padding),padding,padding])
	if slots or (not f4 and not grid10 and len(out)!=len(raw)) or (f4 and not len(raw)<len(out)<0x58000) or (grid10 and not 0x73418<len(out)<=end): raise ValueError('Missing patch area')
	names={sym.name:sym['st_value']&~1 for sym in e.get_section_by_name('.symtab').iter_symbols() if sym.name}
	for (lo,hi,nn) in regions:
		if names[nn.split()[0]]!=address_for(lo): raise ValueError('bad entry address')
	ptr=0x16980 if f4 else 0x147c4
	old=b'FIRMWARE_NAME:Robin_nano_V2.0.8.h' if f4 else b'FIRMWARE_NAME:Robin'
	if raw[struct.unpack_from('<I',raw,ptr)[0]-origin:][:60].split(b'\0')[0]!=old:
		raise ValueError('Unexpected M115')
	m115=e.get_section_by_name('.symtab').get_symbol_by_name('identity')[0]['st_value']
	struct.pack_into('<I',out,ptr,m115)
	spans.append(['M115',hex(ptr),4,4])
	# Both the built-in version text and the About-screen read use this location.
	old=b'VERSION: 2.0.7\0'
	if raw[loc:loc+len(old)]!=old: raise ValueError('Unexpected default display version')
	out[loc:loc+len(old)]=(b'VERSION: 2.8' if community else b'VERSION: 2.6').ljust(len(old),b'\0')
	spans.append(['About fallback',hex(loc),len(old),len(old)])
	print(label,len(out),sha(out),spans)
	Path(label+'.candidate').write_bytes(out)
	Path(label+'.json').write_text(json.dumps(dict(input=expected,output=sha(out),spans=spans,symbols=names),indent='\t')+'\n',encoding='utf-8')
if __name__=='__main__':
	folder=Path(sys.argv[1])
	for info in source:
		build(folder,info)
