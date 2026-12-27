from mesh_build import *
def bundle(folder):
	archive=folder/'Q5.zip'
	if sha(archive.read_bytes())!='1d29f5557face72bddf4171a78cc4a542fc5a557755382397054430ffbe1819e':
		raise ValueError('This is not the inspected factory package')
	files={'Robin_nano.bin':'F103','Robin_nano35.bin':'F407'}
	package=Path('FLSUN-Q5-2.6-GRID9-dual.zip')
	result=sp.run([sys.executable,'-B','mesh_test.py',str(folder)],text=True,capture_output=True)
	print(result.stdout)
	if result.returncode:raise RuntimeError(result.stderr)
	Path('results.txt').write_text(result.stdout,encoding='utf-8')
	with zipfile.ZipFile(package,'w') as z:
		for name,label in files.items():
			b=Path(label+'.candidate').read_bytes()
			rep=json.loads(Path(label+'.json').read_text())
			if sha(b)!=rep['output']:raise ValueError(name)
			z.writestr(name,b,compress_type=zipfile.ZIP_DEFLATED)
	with zipfile.ZipFile(package) as z:
		assert z.testzip() is None and z.namelist()==list(files)
		for name,label in files.items():
			b=z.read(name)
			assert b==Path(label+'.candidate').read_bytes()
			assert b'FIRMWARE_NAME:Robin Q5-2.6-GRID9-'+label.encode()+b'\0' in b
			assert b'VERSION: 2.6\0' in b
			print(name,len(b),sha(b))
	print(package,package.stat().st_size,sha(package.read_bytes()))
if __name__=='__main__':
	folder=Path(sys.argv[1])
	for info in source:
		build(folder,info)
	bundle(folder)
