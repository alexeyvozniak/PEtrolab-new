export const FILTERS = { phase: "Минерал", phase_original: "Название в источнике", phase_group: "Группа в источнике", mineral_class: "Минеральный класс", canonical_group: "Общая группа (справочник)", rock: "Порода", region: "Регион", method: "Метод", observation_kind: "Тип анализа" };
export const referenceKey = row => JSON.stringify([row.dataset_id, row.version, row.source_record_id]);
export const datasetKey = dataset => JSON.stringify([dataset.dataset_id, dataset.version]);
export function referencePreferences(value) {
  const seen = new Set();
  const bounded = (x, max) => typeof x === "string" && x.length > 0 && x.length <= max;
  const datasets = [];
  for (const item of Array.isArray(value?.datasets) ? value.datasets : []) {
    if (!bounded(item?.dataset_id,128) || !bounded(item?.version,300) || seen.has(item.dataset_id) || datasets.length >= 20) continue;
    seen.add(item.dataset_id); datasets.push({ dataset_id: item.dataset_id, version: item.version });
  }
  const filters = Object.fromEntries(Object.keys(FILTERS).flatMap(key => {
    const val = value?.filters?.[key];
    if(key === "observation_kind") return ["aggregate","unknown"].includes(val) ? [[key,val]] : [];
    return typeof val === "string" && val.trim().length && val.trim().length <= 200 ? [[key, val.trim()]] : [];
  }));
  // Enabling a comparison must remain explicit after restarting a project.
  return { datasets, filters };
}


// The current workspace has one common reference selection for its panels.
// A foreign layout with per-panel independent selections must be explicitly reviewed, not silently simplified.
export function referenceConfigFromLayout(layout) {
  const layers = layout.panels.map(panel => panel.reference_layer || null);
  if (!layers.some(Boolean)) return {datasets:[],filters:{},enabled:false};
  const first = referencePreferences(layers[0]);
  const signature = JSON.stringify(first);
  if (!first.datasets.length || layers.some(layer => !layer || Object.entries(layer.filters || {}).some(([key,value]) => !Object.hasOwn(FILTERS,key) && !(key === "domain" && value === "mineral") && !(key === "observation_kind" && value === "measured")) || JSON.stringify(referencePreferences(layer)) !== signature)) {
    throw new Error("В сохранённой раскладке разные литературные выборки панелей; эта версия не может точно восстановить их.");
  }
  return {...first,enabled:true, expected:Object.fromEntries(layout.panels.map(panel => [panel.id,{
    project_projection_sha256:panel.reference_layer.project_projection_sha256,
    reference_projection_sha256:panel.reference_layer.reference_projection_sha256,
  }]))};
}

// Presentation aliases only: the option's actual value is always the canonical string returned by Python.
const RU_LABELS = {silicate:"Силикаты",oxide:"Оксиды",phosphate:"Фосфаты",carbonate:"Карбонаты",sulfide:"Сульфиды",sulfate:"Сульфаты",halide:"Галогениды","native-element":"Самородные элементы",hydroxide:"Гидроксиды",arsenate:"Арсенаты",vanadate:"Ванадаты",borate:"Бораты",nitrate:"Нитраты",chromate:"Хроматы",tungstate:"Вольфраматы",molybdate:"Молибдаты",organic:"Органические минералы",unclassified:"Не классифицировано","amphibole-group":"Амфиболы","pyroxene-group":"Пироксены","feldspar-group":"Полевые шпаты","mica-group":"Слюды","garnet-group":"Гранаты","olivine-group":"Оливины","chlorite-group":"Хлориты","serpentine-group":"Серпентины","mixed-layer-clay":"Смешанослойные глины","epidote-group":"Эпидоты","zeolite-group":"Цеолиты","zircon-group":"Группа циркона","titanite-group":"Титаниты","quartz-group":"Кварц","hollandite-group":"Голландиты","pyrochlore-group":"Пирохлоры","rutile-group":"Группа рутила","spinel-group":"Шпинели","apatite-group":"Апатиты","monazite-group":"Монациты","xenotime-group":"Ксенотимы","calcite-group":"Группа кальцита","dolomite-group":"Группа доломита","norsethite-group":"Норсетит","ancylite-group":"Анкилиты","bastnasite-group":"Бастнезиты","synchysite-group":"Синхизиты","carbocernaite-group":"Карбокернаиты","pyrite-group":"Пириты","chalcopyrite-group":"Халькопириты","galena-group":"Галениты","sphalerite-group":"Сфалериты","baryte-group":"Бариты","feldspathoid-group":"Фельдшпатоиды","melilite-group":"Мелилиты","monticellite-group":"Монтичеллиты","ilmenite-group":"Ильмениты","fluorite-group":"Группа флюорита","brucite-group":"Группа брусита","prehnite-group":"Группа пренита","pumpellyite-group":"Группа пумпеллиита","tourmaline-group":"Турмалины","topaz-group":"Группа топаза","petalite-group":"Группа петалита","columbite-group":"Группа колумбита","triplite-group":"Группа триплита","heterosite-purpurite-group":"Гетерозит–пурпурит","alluaudite-group":"Группа аллюодита","amblygonite-group":"Группа амблигонита","scheelite-group":"Группа шеелита","wolframite-group":"Группа вольфрамита","vesuvianite-group":"Группа везувиана","aragonite-group":"Арагонитовая группа","euxenite-group":"Группа эвксенита","wöhlerite-group":"Группа вёлерита","perovskite-group":"Группа перовскита",sodalite:"Содалит",cancrinite:"Канкринит",rhodochrosite:"Родохрозит",strontianite:"Стронцианит","ancylite-(ce)":"Анкилит-(Ce)",euxenite:"Эвксенит","wöhlerite":"Вёлерит",loparite:"Лопарит",vesuvianite:"Везувиан",malayaite:"Малайаит","titanite-malayaite-solid-solution":"Твёрдый раствор титанит–малайаит",scheelite:"Шеелит",ferberite:"Ферберит",tourmaline:"Турмалин",topaz:"Топаз",petalite:"Петалит",cassiterite:"Касситерит",triplite:"Триплит","heterosite-purpurite":"Гетерозит–пурпурит",varulite:"Варулит",montebrasite:"Монтебразит",fluorite:"Флюорит",brucite:"Брусит",prehnite:"Пренит",pumpellyite:"Пумпеллиит","cr-spinel":"Хромшпинелид",melilite:"Мелилит",monticellite:"Монтичеллит",phlogopite:"Флогопит",biotite:"Биотит",mica:"Слюды",muscovite:"Мусковит",olivine:"Оливин",garnet:"Гранат",clinopyroxene:"Клинопироксен",orthopyroxene:"Ортопироксен",pyroxene:"Пироксен",spinel:"Шпинель",amphibole:"Амфибол",calcite:"Кальцит",apatite:"Апатит",monazite:"Монацит",xenotime:"Ксенотим",perovskite:"Перовскит",feldspar:"Полевой шпат",plagioclase:"Плагиоклаз",dunite:"Дунит",harzburgite:"Гарцбургит",lherzolite:"Лерцолит",peridotite:"Перидотит",eclogite:"Эклогит",carbonatite:"Карбонатит",kimberlite:"Кимберлит",lamprophyre:"Лампрофир",tremolite:"Тремолит","magnesio-hornblende":"Магнезиальная роговая обманка","edenitric hornblende":"Эденитовая роговая обманка",edenite:"Эденит",pargasite:"Паргасит",richterite:"Рихтерит",aegirine:"Эгирин",diopside:"Диопсид",augite:"Авгит",enstatite:"Энстатит",hypersthene:"Гиперстен",pyrope:"Пироп",almandine:"Альмандин",andradite:"Андрадит",grossular:"Гроссуляр",schorlomite:"Шорломит",forsterite:"Форстерит",fayalite:"Фаялит",magnetite:"Магнетит",ilmenite:"Ильменит",chromite:"Хромит",rutile:"Рутил",zircon:"Циркон",titanite:"Титанит",nepheline:"Нефелин",dolomite:"Доломит",quartz:"Кварц",epidote:"Эпидот",chlorite:"Хлорит",albite:"Альбит",pyrite:"Пирит",chalcopyrite:"Халькопирит",sphalerite:"Сфалерит",galena:"Галенит",pyrrhotite:"Пирротин",orthoclase:"Ортоклаз",microcline:"Микроклин",anorthoclase:"Анортоклаз",aegirineaugite:"Эгирин-авгит",phosphates:"Фосфаты",sulfides:"Сульфиды",sulphides:"Сульфиды",carbonates:"Карбонаты",oxides:"Оксиды",silicates:"Силикаты"};
const REVIEWED_LABELS = {
  gahnite:"Ганит", thermaerogenite:"Термаэрогенит", cuprospinel:"Купрошпинель",
  franklinite:"Франклинит", magnesioferrite:"Магнезиоферрит",
  magnesiochromite:"Магнезиохромит", zincochromite:"Цинкохромит",
  "palermoite-bertossaite-pair":"Пара палермоит–бертоссаит",
  "hurlbutite-group":"Группа герлбутита",
  "plumbogummite-group":"Группа плюмбогуммита",
  "antimonide": "Антимониды",
  "sulfosalt": "Сульфосоли",
  "gold-group": "Самородное золото",
  "arsenic-group": "Группа мышьяка",
  "pavonite-series": "Ряд павонита",
  "kobellite-series": "Ряд кобеллита",
  "lillianite-series": "Ряд лиллианита",
  "tetrahedrite-group": "Группа тетраэдрита",
  "bournonite-series": "Ряд бурнонита",
  "arsenopyrite-group": "Группа арсенопирита",
  "cobaltite-group": "Группа кобальтина",
  "stibnite-series": "Ряд антимонита",
  "löllingite-group": "Группа лёллингита",
  "gold": "Золото",
  "native gold": "Самородное золото",
  "native bismuth": "Самородный висмут",
  "barite": "Барит",
  "baryte": "Барит",
  "freibergite": "Фрейбергит: название в источнике"
};
export function referenceDisplayLabel(value) {
  const key = String(value).toLocaleLowerCase("en");
  const ru = Object.hasOwn(REVIEWED_LABELS,key) ? REVIEWED_LABELS[key] : Object.hasOwn(RU_LABELS,key) ? RU_LABELS[key] : null; return ru ? `${ru} (${value})` : String(value);
}
export function referenceColor(dataset) {
  const palette=["#8d5d24","#6d4e90","#386c9a","#a44845","#327c79","#9b731b","#7c5a58","#577b38","#736768","#4c6295","#8a536a","#807d3f"];
  const key=datasetKey(dataset);let n=0;for(const c of key)n=(n*31+c.codePointAt(0))>>>0;
  return palette[n%palette.length];
}
export function referencePresetPreferences(items) {
  if(!Array.isArray(items))return [];
  const seen=new Set(),out=[];
  for(const entry of items){const name=typeof entry?.name==="string"?entry.name.trim():"";const config=referencePreferences(entry);
    if(!name||name.length>80||seen.has(name)||!config.datasets.length||out.length>=20)continue;
    seen.add(name);out.push({name,...config});}
  return out;
}
