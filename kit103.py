import os
from pathlib import Path
import hashlib, json, shutil, base64, re
out=Path('candidate')
info=json.loads((out/'build-info.json').read_text('utf-8-sig'))
assert info['commit']=='8561c4aad6de65f97ea12dafbe02a1ad814f04cf' and info['run_id']=='52984074109'
assert info['installer']=='PetroLab_1.0.4_x64_en-US.msi'
assert hashlib.sha256((out/info['installer']).read_bytes()).hexdigest()==info['sha256']==os.environ['EXPECTED_HASH']
review=Path('review/docs/qa/at14-main-a3982cb')
gallery=(review/'Screens.html').read_text('utf8')
screens=[["layers-ref/AT-28-fields-included-1440.png","d0f302ae51bf0d8d899c9e4ff2e6f5007527618d191418e45907538c2cd20ab7"],["statistics-ref/task.png","3a6449edf5f71f6832fd9de7f2568f26612f2091151bf471b7c91d5b0765b91b"],["statistics-ref/AT-12-comparison-input.png","bd5d8bf1a5963ad332e4874b2b32cc9f415b527ccb9c07845dfa3abd8ba9644a"],["cluster-ref/mixed.png","f2817ef2f7a03fb97aed8f88f1457aeadea2537e3fe0dbba5a61bffa0fb9ae63"],["statistics-ref/AT-12-method-preview-1440.png","7785845730d26b126ffef29455326f1324aea95f5fa818373446dbf1b29b5df1"],["statistics-ref/AT-12-comparison-result.png","441a1fa9940dcb83e8091b6310925e7989fb8854623c89f1e8e31e5e467f3ed2"],["cluster-ref/clusters.png","44c18c28a136d16ed04cdc47a18e9296ad36fbf03b3d195b4e8452b7deb36720"]]
substitutions={}
for name,old in screens:
 data=(Path('captures')/name).read_bytes()
 assert data.startswith(b'\x89PNG') and len(data)>10000
 print(name,hashlib.sha256(data).hexdigest())
 substitutions[old]=base64.b64encode(data).decode()
seen=[]
def change(match):
 h=hashlib.sha256(base64.b64decode(match[1])).hexdigest()
 if h not in substitutions:return match[0]
 seen.append(h)
 return 'base64,'+substitutions[h]
gallery=re.sub('base64,([A-Za-z0-9+/=]+)',change,gallery)
assert len(seen)==14 and all(seen.count(h)==2 for h in substitutions)
(out/'Screens.html').write_text(gallery.replace('a3982cb','8561c4a'),'utf8')
guide=(review/'PetroLab-Guide.html').read_text('utf8')
assert 'Упражнение 20' in guide
guide=guide.replace('Для работы используйте 1.0.1.', 'Для проверки откройте 1.0.4. В листе приёмки есть дополнительная книга EPMA-SIMS.xlsx с двумя столбцами Ni.')
(out/'PetroLab-Guide.html').write_text(guide,'utf8')
form=Path('review-extended.template').read_text('utf8').replace('__SHA256__',info['sha256']).replace('__ARTIFACT__',os.environ['ARTIFACT_ID']).replace('__GALLERY__',hashlib.sha256((out/'Screens.html').read_bytes()).hexdigest())
assert 'Девять заданий' in form and 'EPMA-SIMS.xlsx' in form and info['commit'] in form
form=form.replace('Скачать архив установщика с GitHub','Запасная ссылка на установщик').replace('Войдите в GitHub и распакуйте ZIP.', 'Установщик уже есть в этой папке.')
(out/'Review.html').write_text(form,'utf8')
assert len(list(out.iterdir()))==6
for f in sorted(out.iterdir()):print(f.name,hashlib.sha256(f.read_bytes()).hexdigest())
