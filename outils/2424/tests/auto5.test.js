const test=require('node:test'),assert=require('node:assert/strict')
const F=require('../finale')
const {controleStudio}=require('../actions/soumettre-video')
const C=require('../commun')
const lien='https://www.tiktok.com/@clipgamebybon4/video/1234567890123456789'
test('OFF, révocation, nouvelle révision et veto bloquent au dernier contrôle',t=>{
 const now=new Date('2027-01-02T17:00Z')
 const d={clips:[{code:'M',id:'x'}],soumissions_2424:{demande:{id:'2027-01-02',statut:'EN_ATTENTE',items:[{code:'M',campagne:'C',date_fin:'2027-01-03',lien}]}},
 commandes_studio:{commandes:[]},decisions:{x:{statut:'publie',campagne:'C',chaine:'@clipgamebybon4',lien_tiktok:lien,publie_le:'2027-01-02T11:00Z',lien_verifie_le:'2027-01-02T12:00Z',soumission_2424:'A_SOUMETTRE'}},
 mode_soumission:{auto:true,source:'studio',par:'proprietaire',revision:'R',le:'2027-01-02T10:00Z'},
 reglages:{chaines:[{nom:'@clipgamebybon4',service:'tiktok'}]}}
 t.mock.method(C,'lireJSON',path=>d[require('path').basename(path,'.json')])
 t.mock.method(F,'distant',n=>d[n])
 const run=()=>controleStudio('C',lien,now,'R',true)
 run()
 d.reglages.chaines=[{nom:'@autre',service:'tiktok'}];assert.throws(run)          // compte absent des réglages : jamais soumis
 d.reglages=undefined;assert.throws(run);d.reglages={chaines:[{nom:'@clipgamebybon4'}]};run()
 d.mode_soumission.auto=false;assert.throws(run)
 d.mode_soumission.auto=true;d.mode_soumission.revision='X';assert.throws(run)
 d.mode_soumission.revision='R';d.commandes_studio.commandes.push({action:'refuser_soumission_2424',codes:['M']});assert.throws(run)
})
test('un total de campagne ne cumule pas les lectures',()=>{
 const {fusionnerCampagnes}=require('../donnees'),doc={campagnes:{C:{statut:'REJOINTE'}}}
 for(const gains of [10,10,null])fusionnerCampagnes(doc,[{id:'C',gains}])
 assert.equal(doc.campagnes.C.gains,10)
})
