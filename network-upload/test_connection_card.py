import hashlib,json,re,unittest
from pathlib import Path
from connection_card import wifi_payload,wifi_matrix,ConnectionCard
PASSWORD='SyntheticPhonePassword24'
class ConnectionTests(unittest.TestCase):
    def test_generated_password_has_exact_wifi_qr_format(self):
        self.assertEqual(wifi_payload(PASSWORD),'WIFI:T:WPA;S:Steve-Upload-Test;P:'+PASSWORD+';;')
    def test_control_delimiters_and_unexpected_secrets_refused(self):
        for value in ('x'*23,'x'*25,'x'*23+';', 'x'*23+'\n',None):
            with self.subTest(value=value),self.assertRaises(ValueError):wifi_payload(value)
    def test_qr_has_square_symbol_and_standard_finder_pattern(self):
        matrix=wifi_matrix(PASSWORD);size=len(matrix)
        self.assertTrue(size>=21 and (size-17)%4==0)
        self.assertTrue(all(len(row)==size for row in matrix))
        for ox,oy in [(0,0),(size-7,0),(0,size-7)]:
            for y in range(7):
                for x in range(7):
                    expected=x in (0,6) or y in (0,6) or (2<=x<=4 and 2<=y<=4)
                    self.assertEqual(matrix[oy+y][ox+x],expected)
    def test_vendor_source_matches_pinned_provenance(self):
        base=Path(__file__).parent/'vendor';proof=json.loads((base/'PROVENANCE.json').read_text())
        self.assertRegex(proof['commit'],r'^[a-f0-9]{40}$')
        data=(base/'qrcodegen.py').read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(),proof['sha256'])
        self.assertIn(b'MIT License',data)
if __name__=='__main__':unittest.main()
