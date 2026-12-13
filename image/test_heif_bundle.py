import ast,hashlib,io,json,tempfile,unittest,zipfile
from pathlib import Path
from heif_bundle import payload

class PublicHeifBundle(unittest.TestCase):
    def test_image_pins_and_wrapper_match_owner_accepted_installer(self):
        source=Path(__file__).resolve().parents[1]
        constants={}
        for n in ast.parse((source/'admin/heif-converter/modern_install.py').read_bytes()).body:
            if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('FILES','ZIP_SHA','WRAPPER'):
                constants[n.targets[0].id]=ast.literal_eval(n.value)
        spec=json.loads((source/'image/heif-components.json').read_bytes())
        self.assertEqual(spec['files'],constants['FILES'])
        self.assertEqual(spec['zipSha256'],constants['ZIP_SHA'])
        self.assertEqual((source/'admin/heif-converter/heif-convert').read_bytes(),constants['WRAPPER'])
    def test_exact_inventory_and_component_digest_are_required(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);(root/'image').mkdir()
            def archive(files):
                b=io.BytesIO()
                with zipfile.ZipFile(b,'w') as z:
                    for n,v in files.items():z.writestr(n,v)
                return b.getvalue()
            good=archive({'bin/heif-dec':b'synthetic public executable'})
            spec={'zipSha256':hashlib.sha256(good).hexdigest(),'files':{'bin/heif-dec':hashlib.sha256(b'synthetic public executable').hexdigest()}}
            p=root/'image/heif-components.json';p.write_text(json.dumps(spec))
            self.assertEqual(payload(root,good),{'srv/frameos/tools/heif-modern-v1/bin/heif-dec':b'synthetic public executable'})
            with self.assertRaises(ValueError):payload(root,good+b'changed')
            extra=archive({'bin/heif-dec':b'synthetic public executable','unexpected':b'no'})
            spec['zipSha256']=hashlib.sha256(extra).hexdigest();p.write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError,'inventory'):payload(root,extra)
            spec['zipSha256']=hashlib.sha256(good).hexdigest();spec['files']['bin/heif-dec']='0'*64;p.write_text(json.dumps(spec))
            with self.assertRaisesRegex(ValueError,'component'):payload(root,good)
if __name__=='__main__':unittest.main()
