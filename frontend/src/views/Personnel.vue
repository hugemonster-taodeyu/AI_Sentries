<script setup lang="ts">
import { ref, reactive, computed } from 'vue';
import {
  UserRoundPlus,
  UserRound,
  Search,
  RotateCcw,
  SquarePen,
  Info,
  ChevronLeft,
  ChevronRight,
  ScanFace,
  Check,
} from 'lucide-vue-next';
import { blankPerson, useStation, dateOf, type Person } from '../store';
import Heading from '../components/Heading.vue';
import DateField from '../components/DateField.vue';
import Switch from '../components/Switch.vue';
const store = useStation(),
  d = store.data;
const type = ref('白名单'),
  page = ref(1);
const filter = () => ({ text: '', role: '', state: '', expiry: '' });
const f = reactive(filter()),
  q = ref(filter());
const form = ref(blankPerson()),
  active = ref<Person>(),
  nameInput = ref<HTMLInputElement>();
const error = ref('');
const valid = (p: Person) => (!p.expiry ? '未登记' : p.expiry < dateOf(new Date()) ? '已过期' : '有效');
const filtered = computed(() =>
  d.people.filter(
    (p) =>
      p.type === type.value &&
      [p.code, p.name, p.badge].some((x) => x.includes(q.value.text.trim())) &&
      (!q.value.role || q.value.role === p.role) &&
      (!q.value.state || q.value.state === (p.enabled ? '已启用' : '已停用')) &&
      (!q.value.expiry || q.value.expiry === valid(p)),
  ),
);
function apply() {
  q.value = { ...f };
  page.value = 1;
}
function reset() {
  Object.assign(f, filter());
  apply();
}
function open(p?: Person) {
  active.value = p;
  form.value = p ? { ...p } : blankPerson(type.value);
  error.value = '';
}
async function save() {
  if (!form.value.name || !form.value.code) {
    error.value = '请填写姓名和工号';
    return;
  }
  if (d.people.some((p) => p.id !== active.value?.id && p.code === form.value.code)) {
    error.value = '工号已存在，请核对';
    return;
  }
  const { id, ...body } = form.value;
  if (!(await store.save(id ? 'people/' + id : 'people', body, id ? 'PUT' : 'POST'))) return;
  open();
  reset();
  store.notify('人员资料已保存');
}
function newPerson() {
  open();
  nameInput.value?.focus();
}
function switchType(n: string) {
  type.value = n;
  reset();
  open();
}
</script>
<template>
  <Heading title="人员管理" badge="人员准入"
    ><button class="primary" @click="newPerson"><UserRoundPlus />新增人员</button></Heading
  >
  <form class="panel filters" @submit.prevent="apply">
    <label class="field search"
      ><Search /><input v-model="f.text" placeholder="搜索姓名、工号或电子工牌"
    /></label>
    <select v-model="f.role">
      <option value="">全部角色</option>
      <option>操作人</option>
      <option>监护人</option>
    </select>
    <select v-model="f.expiry">
      <option value="">全部资质状态</option>
      <option>有效</option>
      <option>已过期</option>
      <option>未登记</option>
    </select>
    <select v-model="f.state">
      <option value="">全部启用状态</option>
      <option>已启用</option>
      <option>已停用</option>
    </select>
    <button class="primary push"><Search />查询</button
    ><button type="button" @click="reset"><RotateCcw />重置</button>
  </form>
  <div class="list-layout">
    <section class="panel">
      <div class="tabs">
        <button
          v-for="n in ['白名单', '黑名单']"
          :key="n"
          :class="{ selected: type === n }"
          @click="switchType(n)"
        >
          {{ n }}
        </button>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>姓名</th>
              <th>工号</th>
              <th>角色</th>
              <th>{{ type === '白名单' ? '资质有效期' : '列入原因' }}</th>
              <th>电子工牌</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="p in filtered.slice((page - 1) * 10, page * 10)"
              :key="p.code || p.name"
              @click="open(p)"
              :class="{ chosen: p.id === active?.id }"
            >
              <td>
                <span class="row"
                  ><UserRound class="dim" />{{ p.name }}<small v-if="!p.enabled">停用</small></span
                >
              </td>
              <td>{{ p.code || '—' }}</td>
              <td>
                <span class="tag" :class="p.role === '操作人' ? 'cyan' : 'green'">{{ p.role }}</span>
              </td>
              <td>{{ (type === '白名单' ? p.expiry : p.reason) || '—' }}</td>
              <td>{{ p.badge || '—' }}</td>
              <td>
                <button class="link"><SquarePen />编辑</button>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-if="!filtered.length" class="empty">暂无人员记录</div>
        <small class="row note"><Info />未提供的人员资料以「—」显示</small>
      </div>
      <div class="foot">
        共 {{ filtered.length }} 条记录<button
          class="push"
          title="上一页"
          :disabled="page === 1"
          @click="page--"
        >
          <ChevronLeft /></button
        ><button class="active">{{ page }}</button
        ><button title="下一页" :disabled="page * 10 >= filtered.length" @click="page++">
          <ChevronRight />
        </button>
      </div>
    </section>
    <form class="panel dialog-form" @submit.prevent="save">
      <h2>
        {{ active ? '编辑人员' : '人员登记'
        }}<span class="tag push" :class="type === '白名单' ? 'cyan' : 'red'">{{ type }}</span>
      </h2>
      <div class="row capture">
        <ScanFace class="dim" /><small>人脸核验尚未接入。当前仅登记人员及资质资料。</small>
      </div>
      <div class="inputs">
        <label
          >姓名<input ref="nameInput" required v-model.trim="form.name" maxlength="12" placeholder="输入姓名"
        /></label>
        <label
          >工号<input required v-model="form.code" pattern="[0-9]{9}" maxlength="9" placeholder="9 位数字"
        /></label>
        <label
          >人员角色<select v-model="form.role">
            <option>操作人</option>
            <option>监护人</option>
          </select></label
        >
        <div class="expires">资质有效期<DateField v-model="form.expiry" /></div>
        <label>电子工牌<input v-model="form.badge" maxlength="24" placeholder="输入工牌编号" /></label>
        <label v-if="type === '黑名单'"
          >列入原因<input v-model.trim="form.reason" required maxlength="32"
        /></label>
      </div>
      <div class="row">启用人员<Switch class="push" v-model="form.enabled" label="启用人员" /></div>
      <small class="red" v-if="error">{{ error }}</small>
      <div class="actions">
        <button type="button" @click="open()">清空</button
        ><button class="primary" :disabled="store.busy"><Check />保存人员</button>
      </div>
    </form>
  </div>
</template>
<style scoped lang="scss">
.search {
  width: 398rem;
}
.filters select {
  width: 222rem;
}
.note {
  margin-top: 18rem;
}
.capture {
  padding: 0 0 25rem;
  gap: 20rem;
  border-bottom: 1px solid var(--line);
}
.portrait {
  border: 1px dashed #28485f;
  border-radius: 15rem;
  width: 125rem;
  height: 125rem;
  display: grid;
  justify-items: center;
  align-content: center;
  gap: 12rem;
  color: var(--dim);
  font-size: 17rem;
  overflow: hidden;
}
.portrait img {
  width: 100%;
  height: 125rem;
  object-fit: contain;
}
.portrait svg {
  width: 38rem;
  height: 38rem;
}
.capture small {
  display: block;
  margin: 9rem 0 13rem;
}
.capture button {
  height: 42rem;
}
.expires .field.calendar {width:100%;}
.expires {
  min-width:0;
  display: grid;
  gap: 8rem;
  font-size: 18rem;
  color: var(--soft);
}
.inputs label:nth-child(5) {
  grid-column: 1/-1;
}
.actions {
  border-top: 1px solid var(--line);
  padding-top: 20rem;
}
.actions .primary {
  flex: 1;
}
h2 .tag {
  font-weight: 400;
}
td {
  max-width: 190rem;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
