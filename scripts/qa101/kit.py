from pathlib import Path
import hashlib, json, shutil, base64, re
out=Path('candidate')
info=json.loads((out/'build-info.json').read_text('utf-8-sig'))
assert info['commit']=='a3982cbe7bbb950a7193189378cb088bdb07c4f2' and info['run_id']=='51682717135'
assert info['installer']=='PetroLab_1.0.1_x64_en-US.msi'
assert hashlib.sha256((out/info['installer']).read_bytes()).hexdigest()==info['sha256']=='9b22301ae3b62a0b9851643957a085589e6ecb39d698ae8f38b0e72bf586f1a9'
prior=Path('prior/docs/qa/at14-main-d993bb3')
review=Path('review/docs/qa/at14-main-a3982cb')
gallery=(prior/'screen-review/index.html').read_text('utf8')
screens=[["layers-ref/AT-28-fields-included-1440.png","13c7b2cd1972574a540df26c5b6789547c815e1a05b1f9757fbdea11783870ef","d0f302ae51bf0d8d899c9e4ff2e6f5007527618d191418e45907538c2cd20ab7"],["statistics-ref/task.png","237f1f97907c63efab330aae3f17e7bd8d7084a54805706c795b48c2a5cbe220","3a6449edf5f71f6832fd9de7f2568f26612f2091151bf471b7c91d5b0765b91b"],["statistics-ref/AT-12-comparison-input.png","4a936f04c14f558564421bca0469bf68b0fd8375b12376c96dc08103def8bc6a","bd5d8bf1a5963ad332e4874b2b32cc9f415b527ccb9c07845dfa3abd8ba9644a"],["cluster-ref/mixed.png","72669001cd3a4cc9d27aafe4ee3a39bf1e595c6a2a66abe84404bbccefc13c08","f2817ef2f7a03fb97aed8f88f1457aeadea2537e3fe0dbba5a61bffa0fb9ae63"],["statistics-ref/AT-12-method-preview-1440.png","5818d6ad7083207fb4146020498cc543572a6d3f26444564aee6df97fa0bf2c2","7785845730d26b126ffef29455326f1324aea95f5fa818373446dbf1b29b5df1"],["statistics-ref/AT-12-comparison-result.png","669afdf82997de736953d7b045e4d6ef14826aea6eeb15fde05888f688b7b90b","441a1fa9940dcb83e8091b6310925e7989fb8854623c89f1e8e31e5e467f3ed2"],["cluster-ref/clusters.png","75017ef0de32fc3d6ee50b8fd02734adf3af9bc3aac2251bca14eb8cc79494d4","44c18c28a136d16ed04cdc47a18e9296ad36fbf03b3d195b4e8452b7deb36720"]]
substitutions={}
for name,old,new in screens:
 data=(Path('captures')/name).read_bytes()
 assert hashlib.sha256(data).hexdigest()==new
 substitutions[old]=base64.b64encode(data).decode()
seen=[]
def change(match):
 h=hashlib.sha256(base64.b64decode(match[1])).hexdigest()
 if h not in substitutions:return match[0]
 seen.append(h)
 return 'base64,'+substitutions[h]
gallery=re.sub('base64,([A-Za-z0-9+/=]+)',change,gallery)
assert len(seen)==14 and all(seen.count(h)==2 for h in substitutions)
(out/'Screens.html').write_text(gallery.replace('d993bb3','a3982cb'),'utf8')
shutil.copyfile(prior/'PetroLab-Guide.html',out/'PetroLab-Guide.html')
form=(review/'Review.html').read_text('utf8')
assert info['sha256'] in form and info['commit'] in form
form=form.replace('<h1>Проверка перед выпуском</h1>', '<h1>Проверка перед выпуском</h1><p><a href="Screens.html" target="_blank">Семь экранов версии 1.0.1 для согласования</a>. Укажите отдельно, какие экраны можно принять за эталон.</p>').replace('Скачать архив установщика с GitHub','Запасная ссылка на установщик').replace('Войдите в GitHub и распакуйте ZIP.', 'Установщик уже есть в этой папке.')
(out/'Review.html').write_text(form,'utf8')
assert len(list(out.iterdir()))==6
print('Seven captures verified, MSI_SHA256='+info['sha256'])
