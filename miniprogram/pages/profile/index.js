const store = require('../../store')
const fields = [
  {key:'name',label:'猫咪名称'},{key:'breed',label:'品种'},{key:'coat',label:'毛色 / 毛长'},
  {key:'weight',label:'体重（kg）'},{key:'condition',label:'慢性疾病'},{key:'surgery',label:'近期手术'}
]
Page({
  data:{ fields, profile:{}, sexes:['未知','男孩子','女孩子'], neuterOptions:['未知','已绝育','未绝育'] },
  onShow() { const profile = store.getProfile(); this.setData({profile, sexIndex:Math.max(0,this.data.sexes.indexOf(profile.sex)), neuterIndex:Math.max(0,this.data.neuterOptions.indexOf(profile.neutered))}) },
  birth(e) { this.setData({'profile.birth':e.detail.value}) },
  select(e) {
    const sex = e.currentTarget.dataset.field === 'sex'
    this.setData({[sex ? 'sexIndex':'neuterIndex']: Number(e.detail.value), [sex ? 'profile.sex':'profile.neutered']:(sex ? this.data.sexes:this.data.neuterOptions)[Number(e.detail.value)]})
  },
  save(e) {
    const data = Object.assign({}, this.data.profile, e.detail.value)
    data.name = data.name.trim()
    const message = !data.name ? '请输入猫咪名称' : data.weight && !(Number(data.weight)>=0.1 && Number(data.weight)<=30) ? '体重范围为 0.1 至 30 kg' : data.birth && Date.parse(data.birth)>Date.now() ? '出生日期不能晚于今天' : ''
    if (message) return wx.showToast({title:message,icon:'none'})
    try { store.saveProfile(data); this.onShow(); wx.showToast({title:'档案已保存'}) }
    catch { wx.showToast({title:'保存失败',icon:'none'}) }
  },
  clear() {
    wx.showModal({title:'删除全部本地数据？',content:'猫咪档案和观察记录将一并删除，无法恢复。',success:r=>{
      if (r.confirm) { try { store.clear(); this.onShow(); wx.showToast({title:'已删除'}) } catch { wx.showToast({title:'删除失败',icon:'none'}) } }
    }})
  }
})
