import copy
import json
import unittest
from s9tool.otistx_profile_document import SECTIONS, assess


def fixture():
    return {'schema_version':1, 'profile_id':'fixture', 'profile_version':1, 'name':'Fixture only',
            'created_at':'2026-10-26T00:00:00+07:00', 'updated_at':'2026-10-26T00:00:00+07:00',
            'template_id':None, 'sections':{key:{} for key in SECTIONS}, 'reference_evidence':[]}


class ProfileDocumentTests(unittest.TestCase):
    def test_structure_never_grants_activation_or_reference_authenticity(self):
        value=fixture();value['sections']['build']={'model':'FICTIONAL_MODEL'}
        result=assess(value)
        self.assertEqual(result['status'],'STRUCTURALLY_VALID')
        self.assertFalse(result['activation_allowed'])
        self.assertEqual(result['reference_authenticity'],'NOT_VERIFIED')
        self.assertEqual(result['semantic_consistency'],'NOT_EVALUATED')

    def test_each_required_section_must_be_explicit(self):
        self.assertEqual(len(SECTIONS),19)
        for key in SECTIONS:
            value=fixture();value['sections'].pop(key)
            self.assertEqual(assess(value)['status'],'STRUCTURALLY_INVALID')

    def test_service_owned_or_unknown_fields_cannot_be_imported(self):
        for key in ('active','verified','generation','activation_id','unexpected'):
            value=fixture();value[key]=True
            self.assertEqual(assess(value)['status'],'STRUCTURALLY_INVALID')

    def test_metadata_types_dates_versions_and_reserved_id(self):
        for field,bad in [('profile_id','NONE'),('profile_id','../path'),('profile_version',True),
                          ('profile_version',0),('profile_version',1 << 63),('schema_version',True),
                          ('created_at','2026-10-26'),('updated_at','2026-10-25T00:00:00+07:00'),
                          ('name',' '),('template_id',True),('reference_evidence',[True])]:
            value=fixture();value[field]=bad
            self.assertEqual(assess(value)['status'],'STRUCTURALLY_INVALID',(field,bad))

    def test_duplicate_keys_nonfinite_and_byte_limits_are_rejected(self):
        for value in ('{"profile_id":"a","profile_id":"b"}', '{"x":NaN}',
                      {'x':float('inf')}, {'x':'x'*262144}, {'x':object()}):
            self.assertEqual(assess(value)['status'],'STRUCTURALLY_INVALID')

    def test_input_is_not_mutated_and_strings_do_not_coerce(self):
        value=fixture();original=copy.deepcopy(value)
        self.assertEqual(assess(json.dumps(value))['status'],'STRUCTURALLY_VALID')
        self.assertEqual(value,original)
        value['profile_version']='1'
        self.assertEqual(assess(value)['status'],'STRUCTURALLY_INVALID')

    def test_section_and_evidence_shapes_are_checked(self):
        for replacement in (None, [], {'unknown':{}}, {**fixture()['sections'],'cpu':None}):
            value=fixture();value['sections']=replacement
            self.assertEqual(assess(value)['status'],'STRUCTURALLY_INVALID')

    def test_timestamp_subset_matches_java_offset_datetime_boundary(self):
        for text in ('2026-10-26 00:00:00+07:00','20261026T00:00:00Z',
                     '2026-W44-1T00:00:00Z','2026-10-26T00:00:00.1234567Z',
                     '2026-10-26T00:00:00+18:01','2026-10-26T24:00:00Z',
                     '2026-10-26T00:00:60Z','2026-10-26T00:00:00+07:00:01',
                     '2026-10-26T00:00:00+00:60'):
            value=fixture();value['created_at']=value['updated_at']=text
            self.assertEqual(assess(value)['status'],'STRUCTURALLY_INVALID',text)
        value=fixture();value['created_at']=value['updated_at']='2026-10-26T00:00:00.123456Z'
        self.assertEqual(assess(value)['status'],'STRUCTURALLY_VALID')


if __name__=='__main__':unittest.main()
