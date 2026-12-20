import os, shutil, sys
from datetime import datetime

import urllib.parse
import subprocess
from pathlib import Path

from django.db import models
from django.contrib.auth.models import User
from django.conf import settings
from django.utils import timezone

from wagtail.models import Page
from wagtail.fields import RichTextField
from wagtail.admin.panels import FieldPanel, PageChooserPanel

gabcFolder = os.path.join("nocturnale", "static", "gabc")
pngFolder = os.path.join("nocturnale", "static", "pngs")
pngUrlPrefix = "/static/pngs/"
gabcUrlPrefix = "/static/gabc/"

GIT_WORKDIR = Path("nocturnale/static")

def run_git(*args):
    """
    Runs a git command in nocturnale/static, somewhat safely.
    Raises an exception if the command fails.
    Ignores stdout
    """
    try:
      subprocess.run(
          ["git", *args],
          cwd=GIT_WORKDIR,
          check=True,
      )
    except subprocess.CalledProcessError as e:
      print("=== GIT ERROR ===")
      print("Command:", e.cmd)
      print("Return code:", e.returncode)
      print("STDOUT:", e.stdout)
      print("STDERR:", e.stderr)
      raise

def git_has_changes():
    """
    Runs git status and returns a boolean indicating if there are changes to commit.
    """
    result = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=GIT_WORKDIR,
        capture_output=True,
        text=True
    )
    return result.stdout.strip() != ""

def git_stdout(*args):
    """
    Runs a git command and captures the output, and return it.
    """
    result = subprocess.run(
        ["git", *args],
        cwd=GIT_WORKDIR,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout

class HomePage(Page):
    """Somewhat generic page model.
    The parent Page class has a 'title' attribute and the associated content panel, plus metadata."""
    templates = "home/home_page.html"
    # this is the contents of the page
    text = RichTextField(blank=True)
    # this image has its content_panel in the admin, but is not yet used.
    image = models.ForeignKey(
        "wagtailimages.Image",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # added fields should be added there as well in order to be editable in the admin.
    content_panels = Page.content_panels + [
        FieldPanel("image"),
        FieldPanel("text"),
    ]

class Source(models.Model):
    siglum = models.CharField(max_length=100, blank=False)
    # should be of the form http://baseurl.../.../{}/..." where {} will be replaced with the folio number
    urlpattern = models.CharField(max_length=200, blank=True)
    def __str__(self):
      return self.siglum

class TimeStampedModel(models.Model):
    """Abstract base class that adds created_at and updated_at fields to models."""
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        abstract = True
        get_latest_by = "updated_at"

class Proposal(TimeStampedModel):
    """This class represents a bit of GABC code and associated metadata,
    submitted by a user as restitution of a given chant."""
    chant = models.ForeignKey("Chant", related_name="proposals", null=False, on_delete=models.CASCADE)
    submitter = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="proposals", null=False, on_delete=models.PROTECT)
    # this version field is not used at the time.
    version = models.CharField(max_length=100, blank=True)
    # when a chant gets its first proposal, it should go from MISSING to POPULATED
    source = models.ForeignKey("Source", related_name="proposals", null=True, on_delete=models.SET_NULL)
    sourcepage = models.CharField(max_length=10, blank=True)
    nabc_status = models.CharField(max_length=10, choices=[(x,x) for x in ["none", "auth", "arfv", "fake"]], null=False, blank=False, default="none")
    def save(self, *args, **kwargs):
      if 'submitter' in kwargs:
        self.submitter = kwargs['submitter']
      if 'version' not in kwargs:
        self.version = self.submitter.username
      if 'chant' in kwargs:
        self.chant = kwargs['chant']
      if self.chant.status == "MISSING":
        self.chant.status = "POPULATED"
        self.chant.save()
      super(Proposal, self).save(*args, **kwargs)
    def __str__(self):
      return (self.chant.code + " by " + self.submitter.username)
    def filename(self):
      return self.chant.code + "_" + self.submitter.username + ".gabc"
    def filepath(self):
      return os.path.join(gabcFolder, self.filename())
    def imgname(self):
      return self.chant.code + "_" + self.submitter.username + ".png"
    def imgpath(self):
      return os.path.join(pngFolder, self.imgname())
    def imgurl(self):
      return pngUrlPrefix+self.imgname()
    def gabcurl(self):
      return gabcUrlPrefix+self.filename()
    def makefile(self, gabc, mode, differentia):
      if mode is None:
        mode = ""
      if differentia is None:
        differentia = ""
      f = open(self.filepath(), 'w')
      f.write("name:{};\n".format(self.chant.incipit))
      f.write("office-part:{};\n".format(self.chant.office_part))
      f.write("mode:{}{};\n".format(mode, differentia))
      f.write("submitter:{};\n".format(self.submitter.username))
      if "|" in gabc:
        f.write("nabc-lines:1;\n")
      f.write("%%\n")
      f.write(gabc+"\n")
      f.close()
    def select(self, commitmsg=None):
      fpath = self.filepath()
      new_fpath = os.path.join(gabcFolder, self.chant.code + ".gabc")
      shutil.copyfile(fpath, new_fpath)
      if not commitmsg:
        commitmsg = "'{} was selected from the command line.'".format(self.chant.code)
      if git_has_changes():
        run_git("add", "gabc")
        run_git("commit", "-m", commitmsg)
        run_git("fetch")
        run_git("rebase", "origin/main")
        run_git("push")
      else:
        raise ValueError("git status empty")
    def makepng(self):
      self.updated_at = timezone.now()
      self.save(update_fields=["updated_at"])
      variant = self.chant.initial_variant if self.chant.initial_style == "double" else ""
      os.system("./tex_build/build.py "+os.path.join(gabcFolder, self.filename())+" "+pngFolder+" "+self.chant.initial_style+" "+variant+" &")
    def sourceurl(self):
      if (self.source and self.source.urlpattern):
        return self.source.urlpattern.format(self.sourcepage)
      else:
        return ""
    def gabc_mode_diff(self):
      return parse_gabc_file(self.filepath())
    def url_encoded_gabc(self):
      return urllib.parse.quote(self.gabc_mode_diff()[0])
    def update(self, gabc=None, mode=None, differentia=None, commitmsg=None):
      """General-purpose method for updating an existing proposal. Called with all params upon creation, may be called with less params, in which case current params from the proposal file will be reused."""
      try:
        os.remove(self.imgpath())
      except Exception:
        pass
      (old_gabc, old_mode, old_diff) = self.gabc_mode_diff()
      if not gabc:
        gabc = old_gabc
      if not mode:
        mode = old_mode
      if not differentia:
        differentia = old_diff
      # if no commit message was provided (e.g. by view edit_proposal) a default one is made
      if not commitmsg:
        commitmsg = self.chant.code + " by " + self.submitter.username + " was updated from the command line."
      self.makefile(gabc, mode, differentia)
      # if the chant has a selected proposal, we keep it, but mark the chant as reviewed.
      if self.chant.status == "SELECTED":
        self.chant.status = "REVIEWED"
        self.chant.save()
        f = self.chant.feast
        if set([c.status for c in f.chants.all()]).issubset({"SELECTED", "REVIEWED"}):
          f.status = "REVIEWED"
          f.save()
        if set([c.status for c in f.chants.filter(office_part="re")]).issubset({"SELECTED", "REVIEWED"}):
          f.re_status = "REVIEWED"
          f.save()
        if set([c.status for c in f.chants.exclude(office_part="re")]).issubset({"SELECTED", "REVIEWED"}):
          f.an_status = "REVIEWED"
          f.save()
      self.makepng()
      if git_has_changes():
        run_git("add", "gabc")
        commit_args = ["commit", "-m", commitmsg]
        commit_args += ["--author", f'{self.submitter.username} <{self.submitter.username}@marteo.fr>']
        run_git(*commit_args)
        run_git("fetch")
        run_git("rebase", "origin/main")
        run_git("push")
      else:
        raise ValueError("git status empty")

class Chant(TimeStampedModel):
    """This class represents a chant entry, that is, a specific sung part of a given day's Matins.
    A number of proposals are associated with a given Chant entry, one of which may be 'selected' (for insertion in the GABC reference files)."""
    selected_proposal = models.ForeignKey("Proposal", null=True, on_delete=models.SET_NULL, related_name="chant_where_this_is_selected")
    feast = models.ForeignKey("Feast", null=False, on_delete=models.PROTECT, related_name="chants")
    code = models.CharField(max_length=20, null=False, default="ERROR", unique=True)
    # never change this value. new chant entries within a feast should be attributed a unique feast_position according to their position.
    feast_position = models.IntegerField(null=False, default=0)
    incipit = models.CharField(max_length=100, null=False, blank=False, default="REMOVE_ME")
    cantus_id = models.CharField(max_length=20, null=True, blank=True)
    # all chants should be of office-part an, ps, hy, re, or; according to Gregobase classification of genres.
    office_part = models.CharField(max_length=10, null=False, blank=False, default="ERROR")
    # if a chant has related chants, e.g. duplicates, or chants that share a common refrain, or are mostly identical, then it will point
    # to a related_chants_class which points back to all the "duplication family"
    related_chants_class = models.ForeignKey("RelatedChantsClass", null=True, on_delete=models.SET_NULL, related_name="chants")
    status = models.CharField(max_length=10, choices=[(x,x) for x in ["DEFINITIVE", "REVIEWED", "SELECTED", "POPULATED", "MISSING"]], null=False, blank=False, default="MISSING")
    # style of the score initial: none, normal (Zallman Caps), large (DescleeFlora), double (SolesmesCaps)
    initial_style = models.CharField(max_length=10, choices=[(x,x) for x in ["none", "normal", "large", "double"]], null=False, blank=False, default="normal")
    # stylistic set of the SolesmesCaps font to load for a double initial: empty (default glyphs), or ss01 to ss04
    initial_variant = models.CharField(max_length=10, choices=[(x,x) for x in ["", "ss01", "ss02", "ss03", "ss04"]], null=False, blank=True, default="")
    def __str__(self):
      return self.code

class RelatedChantsClass(TimeStampedModel):
    """This class has no fields, its only role is to point back to the list of chants that point to a given instance of this class,
    in order to easily access duplicates of a given chant."""
    pass

def get_table_upload_path(table, filename):
  return 'tables/'+table.chant.code+'__'+''.join(x for x in filename if x.isalpha() or x == "_" or x == ".")

class Table(TimeStampedModel):
    """This class represents a comparative table associated to a particular chant."""
    chant = models.ForeignKey("Chant", null=False, on_delete=models.PROTECT, related_name="tables")
    tablefile = models.FileField(upload_to=get_table_upload_path)
    uploader = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="tables", null=False, on_delete=models.PROTECT)
    upload_date = models.DateTimeField(default=datetime.now)

class TexSnippet(models.Model):
    """Tex snippet entry model"""
    tex_code = models.TextField()
    feast = models.ForeignKey("Feast", null=False, on_delete=models.PROTECT)
    code = models.CharField(max_length=10)
    feast_position = models.IntegerField()
    def filename(self):
      return self.code + ".tex"

class Feast(models.Model):
    """This class represents not only a feast, but any liturgical day. All informations pertinent to printing this day in the book are here.
    The book might display the name of this day 'title' (mandatory), its exact calendar day 'day', its rank under both sets of rubrics.
    Every feast has an identification code that will prefix its chants' identification code: F1..F7 for Sun..Sat, A1 for 1st Week of Advent, etc.
    A feasts has chants, and tex snippets (rubrics), which are intertwined according to their 'feast_position' field.
    """
    day = models.CharField(max_length = 300, null=True, blank=True)
    title = models.CharField(max_length = 300, null=False, default="REMOVE_ME")
    rank_54 = models.CharField(max_length = 200, null=True, blank=True)
    rank_60 = models.CharField(max_length = 200, null=True, blank=True)
    code = models.CharField(max_length = 10, null=False, default="ERROR", unique=True)
    # currently, ordinary = 10, tempore = 100, psanctis = 2350, csanctis = 5290
    order = models.IntegerField(null=False, default=0)
    # the contents of 'header' will be displayed on the page's header throughout the feast.
    header = models.CharField(max_length = 200, null=True, blank=True)
    # 1 is for the most solemn occasions, 2 is for all feasts and sundays, 3 is normally for ferias.
    title_level = models.IntegerField(null=False, default=1)
    status = models.CharField(max_length=10, choices=[(x,x) for x in ["DEFINITIVE", "REVIEWED", "SELECTED", "POPULATED", "MISSING"]], null=False, blank=False, default="MISSING")
    re_status = models.CharField(max_length=10, choices=[(x,x) for x in ["DEFINITIVE", "REVIEWED", "SELECTED", "POPULATED", "MISSING"]], null=False, blank=False, default="MISSING")
    an_status = models.CharField(max_length=10, choices=[(x,x) for x in ["DEFINITIVE", "REVIEWED", "SELECTED", "POPULATED", "MISSING"]], null=False, blank=False, default="MISSING")
    def __str__(self):
      return self.code

class Comment(TimeStampedModel):
    """A basic Comment model"""
    author = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="comments", null=False, on_delete=models.PROTECT)
    date = models.DateTimeField(default=datetime.now)
    text = models.CharField(max_length=2000, null=False, blank=False)
    proposal = models.ForeignKey("Proposal", related_name="comments", null=False, on_delete=models.CASCADE)
    def __str__(self):
      return self.author.username + " on " + str(self.proposal)
    def save(self, **kwargs):
      super().save(**kwargs)
      ### we create notifications for all users who have previously commented on the proposal on which we are commenting, except the author
      notified_users = set([c.author for c in self.proposal.comments.all()])
      notified_users.remove(self.author)
      for u in notified_users:
        n = Notification(user = u, comment = self)
        n.save()

class Notification(models.Model):
    """The notification a user receives when someone comments their proposal or replies to them"""
    is_read = models.BooleanField(default=False)
    comment = models.ForeignKey("Comment", related_name="notifications", null=False, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="notifications", null=False, on_delete=models.CASCADE)
    def __str__(self):
      return "to " + self.user.username + " about " + str(self.comment)

def parse_gabc_file(filepath):
  try:
    f = open(filepath).read().split("%%")
  except:
    return (None, None, None)
  header = f[0].strip()
  gabc = "%%".join(f[1:]).strip()
  modediff = header.split("mode:")[1].split(";")[0].strip()
  try:
    mode = modediff[0]
  except:
    mode = None
  try:
    diff = modediff[1:]
  except:
    diff = None
  return (gabc, mode, diff)
