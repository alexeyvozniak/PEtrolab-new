"""Independent chemical controls for quantified F versus feldspar confidence."""
from copy import deepcopy
import unittest
from petrolab.mineral_recognition_extended import recognize_mineral_extended
from petrolab.mineral_verification import verify_record

FIELDS=('SiO2','Al2O3','MgO','CaO','Na2O','K2O','FeO','F')
MASSES=dict(SiO2=60.0843,Al2O3=101.9613,Na2O=61.9789,K2O=94.196)


def feldspar(alkali):
    # Independent KAlSi3O8 and NaAlSi3O8 endmember oxide fractions.
    oxides={'SiO2':3*MASSES['SiO2'],'Al2O3':.5*MASSES['Al2O3'],alkali:.5*MASSES[alkali]}
    total=sum(oxides.values())
    return dict.fromkeys(FIELDS,0)|{k:100*x/total for k,x in oxides.items()}


def hypothetical_f_rich(v,f):
    # Numerical overlap only: no specific F-bearing phase asserted.
    return {k:x*(100-f)/100 for k,x in v.items()}|{'F':f}


def record(label, values, units=None):
    return dict(preview_id='symbolic',analysis_domain='mineral',reported_mineral={'value':label,'raw_token':label},
        measurements=[dict(field=k,unit=(units or {}).get(k,'wt.%'),source_header=f'{k} ({(units or {}).get(k,"wt.%")})',
            raw_token=str(v),value_status='below_detection_limit' if v=='<DL' else 'numeric') for k,v in values.items()])


class FRichFeldsparUncertainty(unittest.TestCase):
    def test_independent_ordinary_feldspars_and_f_rich_overlap(self):
        for alkali,target in [('K2O','K-feldspar'),('Na2O','plagioclase')]:
            v=feldspar(alkali)
            for row in (v,{k:x for k,x in v.items() if k!='F'},hypothetical_f_rich(v,.5)):
                p=recognize_mineral_extended(row)
                self.assertEqual((p.target,p.confidence),(target,'high'))
            for f in (2.1,5,8):
                row=hypothetical_f_rich(v,f);p=recognize_mineral_extended(row)
                self.assertFalse(p.target);self.assertEqual(p.confidence,'ambiguous')
                self.assertIn(target,{c.target for c in p.candidates})
                self.assertFalse(any('mica' in c.target for c in p.candidates))
                self.assertIn('quantified F',p.reasons[0]);self.assertIn('unresolved',p.reasons[0])

    def test_source_label_and_quantitative_basis_do_not_make_species(self):
        f=hypothetical_f_rich(feldspar('K2O'),6)
        for label in ('Mica','K-feldspar','Unidentified'):
            r=record(label,f);before=deepcopy(r);v=verify_record(r)
            self.assertEqual(r,before);self.assertEqual(v['reported_mineral'],label)
            self.assertEqual((v['prediction'],v['confidence'],v['accepted']),(None,'ambiguous',None))
        v=verify_record(record('K-feldspar',feldspar('K2O')|{'F':'<DL'}))
        self.assertEqual(v['status'],'insufficient_input');self.assertIsNone(v['prediction'])
        v=verify_record(record('K-feldspar',feldspar('K2O')|{'F':500},units={'F':'ppm'}))
        self.assertEqual((v['prediction'],v['confidence'],v['accepted']),('K-feldspar','high',None))
        quartz=dict.fromkeys(FIELDS,0)|{'SiO2':99,'Al2O3':.1}
        v=verify_record(record('Mica',quartz))
        self.assertEqual((v['prediction'],v['confidence'],v['accepted']),('silica','high',None))
        self.assertEqual(v['status'],'conflict')
