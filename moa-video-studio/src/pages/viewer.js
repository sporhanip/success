'use strict';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
function filter(){const term=$('#search').value.trim().toLocaleLowerCase('ko');const match='도서관의 일상과 문화 홍보영상최종본 (2).mp4'.toLocaleLowerCase('ko').includes(term);$('#video-card').classList.toggle('hidden',!match);$('#empty-library').classList.toggle('hidden',match);}
$('#search').addEventListener('input',filter);
$$('[data-filter]').forEach(b=>b.addEventListener('click',()=>{$$('[data-filter]').forEach(x=>{x.classList.toggle('active',x===b);x.setAttribute('aria-pressed',x===b);});filter();}));
const dialog = $('#player-dialog');
const player = $('#player');
const message = $('#player-message');

function playbackMessage(text = '') {
  message.textContent = text;
  message.hidden = !text;
}
function showLoadError() {
  playbackMessage('영상을 불러오지 못했습니다. 연결을 확인한 뒤 창을 닫고 다시 시도해 주세요.');
}

async function openPlayer() {
  playbackMessage();
  dialog.showModal();
  if (player.error) player.load();
  try {
    await player.play();
  } catch (error) {
    if (!dialog.open || error.name === 'AbortError') return;
    if (error.name === 'NotAllowedError') {
      playbackMessage('영상 아래의 ▶ 버튼을 눌러 재생해 주세요.');
    } else {
      showLoadError();
    }
  }
}

$$('[data-play]').forEach(button => button.addEventListener('click', openPlayer));
$('#close-player').addEventListener('click', () => dialog.close());
dialog.addEventListener('close', () => player.pause());
player.addEventListener('playing', () => playbackMessage());
player.addEventListener('error', showLoadError);
