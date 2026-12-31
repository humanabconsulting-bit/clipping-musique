const test=require('node:test')
const assert=require('node:assert/strict')
const C=require('../commun')
const {controleStudio, verifierAutorisation}=require('../actions/soumettre-video')
const lien='https://www.tiktok.com/@demo/video/1234567890123456789'
const jour='2031-02-01', now=new Date('2031-02-01T12:00Z')
function donnees(t){
 const cmd={action:'soumettre_2424',demande:jour,le:'2031-02-01T10:00Z',codes:['M9999'],selection:{M9999:['C',lien]},par:'proprietaire',source:'studio'}
 const data={
  'clips.json':[{id:'x',code:'M9999'}],
  'decisions.json':{x:{statut:'publie',campagne:'C',chaine:'@demo',lien_tiktok:lien,soumission_2424:'A_SOUMETTRE'}},
  'soumissions_2424.json':{demande:{id:jour,statut:'EN_ATTENTE',items:[{campagne:'C',code:'M9999',lien,date_fin:jour}]}},
  'commandes_studio.json':{commandes:[cmd]}
 }
 t.mock.method(C,'lireJSON',path=>data[require('path').basename(path)])
 return data
}
test('seule la sélection explicite du jour passe le contrôle local', t=>{
 donnees(t);controleStudio('C',lien,now)
 assert.throws(()=>controleStudio('C',lien,new Date('2031-02-02')))
 assert.throws(()=>controleStudio('Z',lien,now))
})
test('un refus ultérieur annule une autorisation', t=>{
 const d=donnees(t);d['commandes_studio.json'].commandes.push({action:'refuser_soumission_2424',demande:jour,le:'2031-02-01T11:00Z',codes:['M9999'],par:'proprietaire',source:'studio'})
 assert.throws(()=>controleStudio('C',lien,now))
})
test('un refus incomplet (sans codes ni date) annule aussi', t=>{
 const d=donnees(t);d['commandes_studio.json'].commandes.push({action:'refuser_soumission_2424',demande:jour})
 assert.throws(()=>controleStudio('C',lien,now))
})
test('un refus visant une autre vidéo ne bloque pas celle-ci', t=>{
 const d=donnees(t);d['commandes_studio.json'].commandes.push({action:'refuser_soumission_2424',demande:jour,le:'2031-02-01T11:00Z',codes:['M0001'],par:'proprietaire',source:'studio'})
 controleStudio('C',lien,now)
})
test('autorisation valable jusqu\'au traitement dans la limite de 48 h', t=>{
 const d=donnees(t)
 // Le lot est régénéré chaque jour (agence.yml) avec le MÊME item ; l'autorisation (le=01-02 10:00Z) date de la veille.
 const relot=idJour=>{d['soumissions_2424.json']={demande:{id:idJour,statut:'EN_ATTENTE',items:[{campagne:'C',code:'M9999',lien,date_fin:'2031-02-10'}]}}}
 relot('2031-02-02');controleStudio('C',lien,new Date('2031-02-02T09:00Z'))          // ~23 h après : OK
 relot('2031-02-03');controleStudio('C',lien,new Date('2031-02-03T09:00Z'))          // ~47 h après : encore valable
 relot('2031-02-03');assert.throws(()=>controleStudio('C',lien,new Date('2031-02-03T11:00Z')))  // > 48 h : expirée
})
test('un compte différent ou une autorisation générique ne passe pas', t=>{
 const d=donnees(t);d['decisions.json'].x.chaine='@autre'
 assert.throws(()=>controleStudio('C',lien,now))
 d['decisions.json'].x.chaine='@demo';delete d['commandes_studio.json'].commandes[0].selection
 assert.throws(()=>controleStudio('C',lien,now))
})
test('anti-doublon avec paramètres et domaine différent',()=>{
 const fiche={statut:'REJOINTE',autorisation_soumission:{par:'proprietaire',le:jour}}
 const pubs={publications:{[lien.replace('www.','')+'?test=1']:{statut:'A_VERIFIER'}}}
 assert.throws(()=>verifierAutorisation(fiche,pubs,'C',lien,lien),/déjà soumise/)
})
test('une commande future ou un refus mal horodaté ne permettent aucun envoi',t=>{
 const d=donnees(t),cmds=d['commandes_studio.json'].commandes
 cmds[0].le='2031-02-01T13:00Z'
 assert.throws(()=>controleStudio('C',lien,now))
 cmds[0].le='2031-02-01T11:00Z'
 cmds.push({...cmds[0],le:'?',action:'refuser_soumission_2424'})
 assert.throws(()=>controleStudio('C',lien,now))
})
