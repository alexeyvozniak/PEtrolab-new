"""Independent ideal mica matrix controls; deficient subtotal is not mineral identity."""
from copy import deepcopy
import unittest
from petrolab.mineral_recognition_extended import recognize_mineral_extended
from petrolab.mineral_recognition import known_major_oxide_mass
from petrolab.mineral_verification import verify_record

M=dict(SiO2=60.0843,Al2O3=101.9613,K2O=94.196,MgO=40.3044,FeO=71.8444,H2O=18.01528)


def ideal_mica(fe):
    # K(Mg_(3-fe)Fe_fe)AlSi3O10(OH)2; H2O only in denominator of this
    # independent synthetic formula. No OH supplied to the recognizer.
    oxide_moles=dict(SiO2=3,Al2O3=.5,K2O=.5,MgO=3-fe,FeO=fe,H2O=1)
    masses={k:v*M[k] for k,v in oxide_moles.items()};total=sum(masses.values())
    return {'CaO':0,'Na2O':0,'F':0}|{k:100*x/total for k,x in masses.items() if k!='H2O'}


def record(label,values):
    return dict(preview_id='symbolic',analysis_domain='mineral',reported_mineral={'value':label,'raw_token':label},
        measurements=[dict(field=k,unit='wt.%',source_header=f'{k} (wt.%)',raw_token=str(v),
                            value_status='below_detection_limit' if v=='<DL' else 'numeric') for k,v in values.items()])


class PartialMicaUncertainty(unittest.TestCase):
    def test_complete_hydrous_mica_and_partial_fe_controls(self):
        mg=ideal_mica(0);mix=ideal_mica(1.5)
        for row in (mg,mix,{k:x for k,x in mg.items() if k!='FeO'}):
            v=recognize_mineral_extended(row)
            self.assertEqual((v.target,v.confidence),('trioctahedral mica','high'))
            self.assertGreater(known_major_oxide_mass(row),90)
        for row in ({k:x for k,x in mix.items() if k!='FeO'},mix|{'FeO':0},mix|{'FeO':float('nan')}):
            self.assertLess(known_major_oxide_mass(row),80)
            v=recognize_mineral_extended(row|{'Total':100})
            self.assertEqual((v.target,v.confidence),('', 'ambiguous'))
            self.assertIn('trioctahedral mica',{c.target for c in v.candidates})
            self.assertIn('known major oxide subtotal',v.reasons[0]);self.assertIn('unresolved',v.reasons[0])
            self.assertFalse(any('chlorite' in c.target for c in v.candidates))

    def test_no_inferred_identity_or_fe_from_reported_label(self):
        mix=ideal_mica(1.5)
        for label in ('Biotite','Chlorite','Unknown'):
            for fe in (None,'<DL',0):
                row={k:x for k,x in mix.items() if k!='FeO'} if fe is None else mix|{'FeO':fe}
                r=record(label,row);before=deepcopy(r);v=verify_record(r)
                self.assertEqual(r,before);self.assertEqual(v['reported_mineral'],label)
                self.assertIsNone(v['prediction']);self.assertIsNone(v['accepted'])
                if fe is None or fe=='<DL':self.assertEqual(v['status'],'insufficient_input')
                else:self.assertEqual(v['confidence'],'ambiguous')
        v=verify_record(record('Biotite',mix));self.assertEqual((v['prediction'],v['confidence'],v['accepted']),('trioctahedral mica','high',None))
